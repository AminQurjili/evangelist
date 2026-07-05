import json
import logging

import pytest

from telbot_agent.llm_provider import (
    DEFAULT_LLM_PROVIDER_BASE_URL,
    LlmProviderClient,
    build_chat_payload,
    build_embedding_payload,
    extract_chat_content,
    extract_embedding,
)


def test_build_chat_payload_uses_openai_compatible_messages():
    payload = build_chat_payload(
        model="deepseek/deepseek-v4-flash",
        system_prompt="You judge relevance.",
        user_prompt="Article text",
        json_response=True,
    )

    assert payload["model"] == "deepseek/deepseek-v4-flash"
    assert payload["messages"] == [
        {"role": "system", "content": "You judge relevance."},
        {"role": "user", "content": "Article text"},
    ]
    assert payload["response_format"] == {"type": "json_object"}


def test_build_embedding_payload_uses_input_list():
    payload = build_embedding_payload(
        model="openai/text-embedding-3-small",
        text="article body",
    )

    assert payload == {
        "model": "openai/text-embedding-3-small",
        "input": ["article body"],
    }


def test_extract_chat_content_from_response():
    content = extract_chat_content({"choices": [{"message": {"content": "summary"}}]})
    assert content == "summary"


def test_extract_chat_content_rejects_null_or_empty_content():
    with pytest.raises(ValueError):
        extract_chat_content({"choices": [{"message": {"content": None}}]})
    with pytest.raises(ValueError):
        extract_chat_content({"choices": [{"message": {"content": "   "}}]})


def test_llm_provider_client_retries_transient_errors(monkeypatch):
    import httpx

    posts = []

    class FakeResponse:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("failed", request=None, response=None)

        def json(self):
            return self._payload

    class FakeHttpClient:
        def __init__(self, *, timeout):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def post(self, url, *, json, headers):
            posts.append(url)
            if len(posts) == 1:
                raise httpx.ConnectError("refused")
            if len(posts) == 2:
                return FakeResponse(503, {"error": "overloaded"})
            return FakeResponse(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    client = LlmProviderClient(api_key="key", retry_backoff_seconds=0)

    response = client.chat_completion({"model": "m"})

    assert response == {"choices": [{"message": {"content": "ok"}}]}
    assert len(posts) == 3


def test_extract_embedding_from_response():
    embedding = extract_embedding({"data": [{"embedding": [0.1, 0.2]}]})
    assert embedding == [0.1, 0.2]


def test_default_llm_provider_base_url_is_openai_compatible():
    assert DEFAULT_LLM_PROVIDER_BASE_URL == "https://openrouter.ai/api/v1"


def test_llm_provider_client_accepts_custom_base_url():
    client = LlmProviderClient(api_key="key", base_url="https://llm.example.com/v1")

    assert client.base_url == "https://llm.example.com/v1"


def test_llm_provider_client_logs_request_and_response_without_api_key(monkeypatch, caplog):
    import httpx

    posts = []

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "summary"}}], "usage": {"total_tokens": 12}}

    class FakeHttpClient:
        def __init__(self, *, timeout):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def post(self, url, *, json, headers):
            posts.append((url, json, headers))
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    client = LlmProviderClient(api_key="secret-key", base_url="https://llm.example.com/v1")
    payload = build_chat_payload(model="model-a", system_prompt="system", user_prompt="user")

    with caplog.at_level(logging.INFO, logger="telbot_agent.observability"):
        response = client.chat_completion(payload)

    assert response["usage"]["total_tokens"] == 12
    events = [json.loads(record.message) for record in caplog.records]
    assert [event["event"] for event in events] == ["llm_provider.request", "llm_provider.response"]
    assert events[0]["payload"]["model"] == "model-a"
    assert events[1]["status_code"] == 200
    assert events[1]["response"]["usage"]["total_tokens"] == 12
    assert "secret-key" not in "\n".join(record.message for record in caplog.records)
