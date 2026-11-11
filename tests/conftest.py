"""Offline fixtures. Isolate even the legacy module-level application bootstrap."""

import asyncio
from copy import deepcopy
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pydantic_settings.sources import DotEnvSettingsSource

# config.py instantiates Settings on import, main.py instantiates an app. Block
# dotenv reads BEFORE either import and redirect that bootstrap into a temp dir.
with TemporaryDirectory(prefix="xumai-test-bootstrap-") as bootstrap:
    with patch.object(DotEnvSettingsSource, "_read_env_files", return_value={}):
        from server import config

        with patch.object(config, "settings", config.Settings(
            _env_file=None, XUMAI_DATA_DIR=bootstrap, XUMAI_SEED_DEMO=False,
            LLM_PROVIDER="openai", OPENAI_API_KEY="", DEEPSEEK_API_KEY="",
        )):
            from server.main import create_app

from server.llm import Usage
from server.pipeline import prompts as P, run_job
from server.store import Store


class FakeLLM:
    provider = "fake"
    model = "offline-test"

    def __init__(self):
        self.calls = []
        self.responses = {
            "extract": {
                "summary": "林舟与小雨在旧桥相遇。", "tension": 55, "pov": "阿舟",
                "characters": [
                    {"name": "阿舟", "aliases": ["林舟"], "facts": ["寻找铜钥匙"],
                     "quote": "林舟走过旧桥"},
                    {"name": "小雨", "facts": ["等候林舟"], "quote": "小雨递来铜钥匙"},
                ],
                "events": [{"title": "桥上相遇", "summary": "小雨交出钥匙",
                            "characters": ["林舟", "阿舟", "小雨"], "weight": 4}],
                "relationships": [{"a": "阿舟", "b": "小雨", "label": "朋友"}],
                "foreshadowing": [{"title": "铜钥匙", "detail": "钥匙开启何处", "type": "plant"}],
                "settings": [{"name": "旧桥", "category": "location"}],
            },
            "cast": {"characters": [
                {"name": "林舟", "aliases": ["阿舟"], "role": "protagonist", "importance": 90},
                {"name": "小雨", "role": "major", "importance": 70},
            ]},
            "plot": {
                "overview": {"logline": "两位朋友寻找钥匙的秘密。",
                             "acts": [{"title": "相遇", "start": 1, "end": 2}]},
                "plotlines": [{"title": "寻钥", "type": "main", "characters": ["阿舟", "小雨"],
                               "events": ["E1-1", "E2-1"]}],
                "events": [{"id": "E1-1", "beat": "inciting", "weight": 4},
                           {"id": "E2-1", "beat": "turn", "weight": 5}],
            },
            "threads": {
                "relationships": [{"a": "阿舟", "b": "小雨", "category": "friend", "label": "朋友"}],
                "foreshadowings": [{"title": "铜钥匙", "plant": {"chapter": 1, "detail": "交出钥匙"},
                                    "payoffs": [{"chapter": 2, "detail": "打开门锁"}],
                                    "characters": ["阿舟"], "status": "resolved"}],
                "settings": [{"name": "旧桥", "category": "location", "chapters": [1, 2]}],
            },
        }
        self.hook = None

    async def json(self, system, user):
        stage = {P.EXTRACT_SYSTEM: "extract", P.CAST_SYSTEM: "cast",
                 P.PLOT_SYSTEM: "plot", P.THREADS_SYSTEM: "threads"}[system]
        self.calls.append((stage, system, user))
        if self.hook:
            self.hook(stage)
        result = self.responses[stage]
        if isinstance(result, Exception):
            raise result
        return deepcopy(result), Usage(11, 7)


def run_pending(app):
    claimed = app.state.store.claim_job()
    assert claimed is not None, "Expected a queued or interrupted job"
    asyncio.run(run_job(app.state.store, app.state.llm, app.state.settings, *claimed))
    return app.state.store.get_book("local", claimed[1])


@pytest.fixture(autouse=True)
def offline_guard(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Tests must not read dotenv, send real HTTP, or invoke subprocesses")

    def no_dotenv(source):
        if source.env_file is not None:
            forbidden()
        return {}

    monkeypatch.setattr(DotEnvSettingsSource, "_read_env_files", no_dotenv)
    # HTTP requests and model invocations are blocked at their outbound edges;
    # asyncio may need socketpair internally on Windows.
    monkeypatch.setattr("httpx.AsyncHTTPTransport.handle_async_request", forbidden)
    monkeypatch.setattr("httpx.HTTPTransport.handle_request", forbidden)
    monkeypatch.setattr("server.llm.CodexLLM._run", forbidden)
    monkeypatch.setattr("subprocess.Popen", forbidden)


@pytest.fixture
def fake_llm():
    return FakeLLM()


@pytest.fixture
def app(tmp_path, fake_llm):
    settings = config.Settings(_env_file=None, XUMAI_DATA_DIR=tmp_path,
                               XUMAI_SEED_DEMO=False)
    return create_app(settings, llm=fake_llm, worker=False)


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite3")


@pytest.fixture
def chapters():
    return [("第一章 相遇", "林舟走过旧桥，小雨递来铜钥匙。"),
            ("第二章 开门", "林舟走过旧桥，小雨递来铜钥匙。两人打开门锁。")]


@pytest.fixture
def book_id(app, chapters):
    return app.state.store.create_book("local", "旧桥", chapters)
