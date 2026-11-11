"""T2 专用隔离夹具，不依赖旧 conftest，也不读取 .env。"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic_settings.sources.providers.dotenv import DotEnvSettingsSource

# config 与 main 有模块级装配；首次导入也必须在隔离目录且禁用 dotenv。
with patch.object(DotEnvSettingsSource, "_read_env_files", return_value={}):
    from server import config


class FakeLLM:
    provider = "fake"
    model = "ingest-test"

    async def json(self, system, user):
        raise AssertionError("导入和分章编辑不得调用模型")


with tempfile.TemporaryDirectory(prefix="xumai-t2-bootstrap-") as bootstrap:
    with patch.object(config, "settings", config.Settings(
        _env_file=None, XUMAI_DATA_DIR=Path(bootstrap), XUMAI_SEED_DEMO=False,
        LLM_PROVIDER="openai", OPENAI_API_KEY="", DEEPSEEK_API_KEY="",
    )), patch("server.llm.build_llm", return_value=FakeLLM()):
        from server.main import create_app


@pytest.fixture
def client(tmp_path):
    def no_dotenv(source):
        if source.env_file is not None:
            raise AssertionError("测试不得读取 .env")
        return {}

    with patch.object(DotEnvSettingsSource, "_read_env_files",
                      new=no_dotenv):
        cfg = config.Settings(_env_file=None, XUMAI_DATA_DIR=tmp_path,
                              XUMAI_SEED_DEMO=False)
        app = create_app(cfg, llm=FakeLLM(), worker=False)
        with TestClient(app) as session:
            yield session
