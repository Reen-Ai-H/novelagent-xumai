"""唯一的模型出口。管线只调用 LLM.json(system, user)，不关心背后是谁。

三个通道共用同一份提示词：
- openai / deepseek：OpenAI 兼容的 chat/completions + JSON 模式。
- codex：调用本机 `codex exec`，使用已登录的 Codex 额度，不需要 API Key。
错误文本一律脱敏：不含 Key、请求头、提示词或模型原始输出。
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import httpx

from .config import PROVIDER_DEFAULTS, Settings


class LLMError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = True, status_code: int | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0


class LLM(Protocol):
    provider: str
    model: str

    async def json(self, system: str, user: str) -> tuple[dict[str, Any], Usage]: ...


def parse_json(text: str) -> dict[str, Any]:
    """容忍 ```json 围栏和前后闲话，取最外层对象。"""

    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("模型没有返回 JSON 对象。") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            raise LLMError("模型返回的 JSON 无法解析。") from None
    if not isinstance(data, dict):
        raise LLMError("模型返回的不是 JSON 对象。")
    return data


class OpenAICompatLLM:
    def __init__(self, provider: str, api_key: str, base_url: str, model: str, timeout: float,
                 *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.provider, self.model = provider, model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._timeout = timeout
        # 整个进程复用一个连接池；transport 只在测试里注入。
        extra = {"transport": transport} if transport is not None else {}
        self._client = httpx.AsyncClient(timeout=timeout, **extra)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def json(self, system: str, user: str) -> tuple[dict[str, Any], Usage]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }
        try:
            response = await self._client.post(self._url, headers=self._headers, json=body)
        except httpx.HTTPError as exc:
            raise LLMError(f"连接模型服务失败（{type(exc).__name__}）。") from None
        if response.status_code in (401, 403):
            raise LLMError("模型 API Key 无效或没有权限。", retryable=False)
        if response.status_code == 429 or response.status_code >= 500:
            raise LLMError(f"模型服务繁忙（HTTP {response.status_code}）。", status_code=response.status_code)
        if response.status_code >= 400:
            raise LLMError(f"模型请求被拒绝（HTTP {response.status_code}）。", retryable=False)
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("模型响应结构异常。") from None
        if not isinstance(content, str):
            raise LLMError("模型响应结构异常。")
        usage = payload.get("usage")
        if usage is None:
            usage = {}
        try:
            if not isinstance(usage, dict):
                raise TypeError
            tokens = Usage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))
        except (TypeError, ValueError, OverflowError):
            raise LLMError("模型响应结构异常。") from None
        return parse_json(content), tokens


def find_codex() -> str | None:
    """定位 Codex 可执行文件。

    npm 装的 `codex` 只是一层 Node 启动脚本，它依赖的平台包在 Windows 上容易被升级或
    杀毒软件弄成半残（脚本还在、二进制找不到）。所以优先直接用包里的原生二进制，
    找不到再退回脚本。CODEX_BIN 可以强制指定路径。
    """

    override = os.environ.get("CODEX_BIN", "").strip()
    if override:
        return override if Path(override).is_file() else None
    shim = shutil.which("codex")
    if not shim:
        return None
    package = Path(shim).resolve().parent / "node_modules" / "@openai" / "codex"
    name = "codex.exe" if os.name == "nt" else "codex"
    try:
        native = sorted(package.glob(f"**/vendor/*/bin/{name}")) if package.is_dir() else []
    except OSError:
        native = []
    return str(native[0]) if native else shim


class CodexLLM:
    """通过 codex exec 借用本机 Codex 登录态。单次调用较慢，只用于本地调效果。"""

    provider = "codex"

    def __init__(self, model: str, timeout: float) -> None:
        self.model = model
        self._timeout = max(timeout, 300.0)
        self._bin = find_codex()

    def _run(self, prompt: str) -> str:
        if not self._bin:
            raise LLMError("未找到 codex 命令，请先安装并登录 Codex CLI。", retryable=False)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "last.txt"
            try:
                proc = subprocess.run(
                    [self._bin, "exec", "--model", self.model, "--sandbox", "read-only",
                     "--skip-git-repo-check", "-c", "model_reasoning_effort=low",
                     "--output-last-message", str(out), "-"],
                    input=prompt.encode("utf-8"), capture_output=True, cwd=tmp,
                    timeout=self._timeout,
                )
            except subprocess.TimeoutExpired:
                raise LLMError("Codex 响应超时。") from None
            if proc.returncode != 0 or not out.exists():
                if b"Missing optional dependency" in proc.stderr or b"Cannot find module" in proc.stderr:
                    raise LLMError("Codex CLI 安装不完整，无法启动。请重新安装：npm install -g @openai/codex",
                                   retryable=False)
                if b"login" in proc.stderr.lower() and b"not" in proc.stderr.lower():
                    raise LLMError("Codex CLI 尚未登录，请先运行 codex login。", retryable=False)
                raise LLMError(f"Codex 调用失败（退出码 {proc.returncode}）。")
            return out.read_text(encoding="utf-8")

    async def json(self, system: str, user: str) -> tuple[dict[str, Any], Usage]:
        prompt = (
            f"{system}\n\n不要读取或修改任何文件，不要运行命令。"
            f"只输出一个 JSON 对象，不要任何解释。\n\n{user}"
        )
        return parse_json(await asyncio.to_thread(self._run, prompt)), Usage()


def _codex_starts(binary: str) -> bool:
    """装了但起不来（例如平台二进制缺失）时，宁可显示「尚未配置模型」，也不要等拆解时才失败。"""

    try:
        return subprocess.run([binary, "--version"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def build_llm(settings: Settings) -> LLM | None:
    provider = settings.resolve_provider()
    if provider in PROVIDER_DEFAULTS:
        base_url, model = PROVIDER_DEFAULTS[provider]
        key = settings.openai_api_key if provider == "openai" else settings.deepseek_api_key
        return OpenAICompatLLM(
            provider, key.strip(), settings.llm_base_url.strip() or base_url,
            settings.llm_model.strip() or model, settings.llm_timeout_seconds,
        )
    if provider == "codex":
        llm = CodexLLM(settings.codex_model, settings.llm_timeout_seconds)
        return llm if llm._bin and _codex_starts(llm._bin) else None
    return None


async def call_with_retry(llm: LLM, system: str, user: str, attempts: int = 3) -> tuple[dict[str, Any], Usage]:
    if attempts < 1:
        raise ValueError("attempts 必须至少为 1")
    last: LLMError | None = None
    for attempt in range(attempts):
        try:
            return await llm.json(system, user)
        except LLMError as exc:
            last = exc
            if not exc.retryable:
                break
            if attempt + 1 < attempts:
                delay = (1.5 * 2 ** attempt + random.uniform(0, 1.5)
                         if exc.status_code == 429 else 1.5 * (attempt + 1))
                await asyncio.sleep(delay)
    assert last is not None
    raise last
