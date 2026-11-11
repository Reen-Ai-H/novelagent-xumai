"""运行配置。Key 只在进程内使用，任何日志、响应、错误文本都不得带出。

模型供应商可切换（LLM_PROVIDER）：
- openai   ：OpenAI 兼容接口 + GPT，当前调效果阶段的基模。
- deepseek ：同一套 OpenAI 兼容协议，效果调好后切换到这里。
- codex    ：不需要 API Key，借用本机已登录的 Codex CLI 额度跑 GPT（仅本地调试）。
- auto     ：有 Key 用 Key（按 base_url 判断），否则回退到 codex，再否则不可用。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]

PROVIDER_DEFAULTS = {
    "openai": ("https://api.openai.com/v1", "gpt-6.1-terra"),
    "deepseek": ("https://api.deepseek.com", "deepseek-chat"),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    llm_provider: Literal["auto", "openai", "deepseek", "codex"] = Field(
        default="auto", validation_alias="LLM_PROVIDER"
    )
    openai_api_key: str = Field(default="", validation_alias="OPENAI_API_KEY")
    deepseek_api_key: str = Field(default="", validation_alias="DEEPSEEK_API_KEY")
    # 留空则使用供应商默认值。
    llm_base_url: str = Field(
        default="", validation_alias=AliasChoices("LLM_BASE_URL", "OPENAI_BASE_URL")
    )
    llm_model: str = Field(default="", validation_alias="LLM_MODEL")
    codex_model: str = Field(default="gpt-6.1-sol", validation_alias="CODEX_MODEL")
    llm_timeout_seconds: float = 180.0
    # 同时分析的章节数；调高前先确认供应商限流额度。
    llm_concurrency: int = Field(default=4, ge=1, le=16, validation_alias="LLM_CONCURRENCY")
    # 单章送入模型的最大字符数，超出部分由管线切窗处理。
    chapter_char_limit: int = Field(default=12000, ge=1)
    # 包含 system、作品信息和人物名单在内的综合调用输入上限。
    synthesis_char_budget: int = Field(default=60000, ge=4096)

    data_dir: Path = Field(default=PROJECT_ROOT / ".xumai_data", validation_alias="XUMAI_DATA_DIR")
    max_upload_bytes: int = 30 * 1024 * 1024
    seed_demo: bool = Field(default=True, validation_alias="XUMAI_SEED_DEMO")
    auth_mode: Literal["local", "accounts"] = Field(default="local", validation_alias="XUMAI_AUTH_MODE")
    cookie_secure: bool = Field(default=False, validation_alias="XUMAI_COOKIE_SECURE")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "xumai.sqlite3"

    def resolve_provider(self) -> str:
        """返回实际生效的供应商；不可用时返回 'unavailable'。"""

        if self.llm_provider == "openai":
            return "openai" if self.openai_api_key.strip() else "unavailable"
        if self.llm_provider == "deepseek":
            return "deepseek" if self.deepseek_api_key.strip() else "unavailable"
        if self.llm_provider == "codex":
            return "codex"
        if self.openai_api_key.strip():
            return "openai"
        if self.deepseek_api_key.strip():
            return "deepseek"
        return "codex"


settings = Settings()
