import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from server.llm import LLMError, OpenAICompatLLM, Usage, call_with_retry, parse_json


@pytest.mark.parametrize("text", ['{"ok": true}', '```json\n{"ok": true}\n```',
                                  '先说明\n{"ok": true}\n以上。'])
def test_parse_json(text):
    assert parse_json(text) == {"ok": True}


@pytest.mark.parametrize("text", ["", "[]", "42", "null", '"text"', '[{"ok": true}]', '{broken}'])
def test_reject_non_object_or_malformed_json(text):
    with pytest.raises(LLMError, match="JSON"):
        parse_json(text)


def make_llm(handler):
    return OpenAICompatLLM("openai", "fake-secret", "https://offline.invalid/v1/",
                           "test-model", 1, transport=httpx.MockTransport(handler))


def test_http_success_request_and_usage():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}],
                                         "usage": {"prompt_tokens": 12, "completion_tokens": 8}})

    result, usage = asyncio.run(make_llm(handler).json("system-test", "user-test"))
    assert result == {"ok": True} and usage == Usage(12, 8)
    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "https://offline.invalid/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer fake-secret"
    assert json.loads(request.content) == {
        "model": "test-model", "messages": [{"role": "system", "content": "system-test"},
                                               {"role": "user", "content": "user-test"}],
        "response_format": {"type": "json_object"}, "temperature": 0.2,
    }


@pytest.mark.parametrize("status,retryable,message", [
    (401, False, "无效"), (403, False, "权限"), (400, False, "被拒绝"),
    (429, True, "繁忙"), (500, True, "繁忙"), (503, True, "繁忙"),
])
def test_http_error_classification(status, retryable, message):
    llm = make_llm(lambda request: httpx.Response(status, text="fake-secret PRIVATE prompt"))
    with pytest.raises(LLMError, match=message) as caught:
        asyncio.run(llm.json("PRIVATE prompt", "novel body"))
    assert caught.value.retryable is retryable
    for private in ("fake-secret", "PRIVATE", "novel body"):
        assert private not in str(caught.value)


@pytest.mark.parametrize("payload", [None, [], {}, {"choices": []},
    {"choices": [{"message": {"content": 123}}]},
    {"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": "bad"}},
    {"choices": [{"message": {"content": "{}"}}], "usage": []},
    {"choices": [{"message": {"content": "{}"}}], "usage": "bad"},
])
def test_malformed_payload_is_llm_error(payload):
    llm = make_llm(lambda request: httpx.Response(200, content=json.dumps(payload)))
    with pytest.raises(LLMError, match="响应结构异常"):
        asyncio.run(llm.json("system", "user"))


def test_non_json_response_is_llm_error():
    llm = make_llm(lambda request: httpx.Response(200, text="<html>PRIVATE response</html>"))
    with pytest.raises(LLMError, match="响应结构异常") as caught:
        asyncio.run(llm.json("system", "user"))
    assert "PRIVATE" not in str(caught.value)


def test_network_error_classification():
    def handler(request):
        raise httpx.ConnectError("fake-secret", request=request)

    with pytest.raises(LLMError, match="连接模型服务失败") as caught:
        asyncio.run(make_llm(handler).json("system", "user"))
    assert caught.value.retryable
    assert "fake-secret" not in str(caught.value)


@pytest.mark.parametrize("retryable,attempts", [(True, 3), (False, 1)])
def test_retry_only_retryable_errors(fake_llm, monkeypatch, retryable, attempts):
    error = LLMError("测试错误", retryable=retryable)
    fake_llm.json = AsyncMock(side_effect=error)
    sleep = AsyncMock()
    monkeypatch.setattr("server.llm.asyncio.sleep", sleep)
    with pytest.raises(LLMError) as caught:
        asyncio.run(call_with_retry(fake_llm, "s", "u"))
    assert caught.value is error
    assert fake_llm.json.await_count == attempts
    assert sleep.await_count == (attempts - 1 if retryable else 0)


def test_retry_recovers(fake_llm, monkeypatch):
    fake_llm.json = AsyncMock(side_effect=[LLMError("繁忙"), ({"ok": True}, Usage(1, 2))])
    monkeypatch.setattr("server.llm.asyncio.sleep", AsyncMock())
    assert asyncio.run(call_with_retry(fake_llm, "s", "u")) == ({"ok": True}, Usage(1, 2))
    assert fake_llm.json.await_count == 2
