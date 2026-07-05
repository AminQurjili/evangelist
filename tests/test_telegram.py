import json
import logging

import pytest

from telbot_agent.telegram import TelegramClient, build_send_message_payload, extract_message_id


def test_build_send_message_payload_uses_markdown():
    payload = build_send_message_payload(
        chat_id="@channel",
        text="*Title*\n\nSummary",
    )

    assert payload == {
        "chat_id": "@channel",
        "text": "*Title*\n\nSummary",
        "parse_mode": "Markdown",
        "disable_web_page_preview": False,
    }


def test_extract_message_id_from_telegram_response():
    assert extract_message_id({"ok": True, "result": {"message_id": 42}}) == 42


def test_send_message_retries_transient_telegram_status(monkeypatch):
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

        def post(self, url, *, json):
            posts.append((url, json, self.timeout))
            if len(posts) == 1:
                return FakeResponse(503, {"ok": False})
            return FakeResponse(200, {"ok": True, "result": {"message_id": 77}})

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)

    client = TelegramClient(
        bot_token="token",
        chat_id="@channel",
        timeout_seconds=9,
        max_attempts=2,
        retry_backoff_seconds=0,
    )

    assert client.send_message("hello") == 77
    assert len(posts) == 2
    assert posts[0] == (
        "https://api.telegram.org/bottoken/sendMessage",
        build_send_message_payload(chat_id="@channel", text="hello"),
        9,
    )


class _FakeClientBase:
    def __init__(self, *, timeout):
        self.timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return None


def test_send_message_does_not_retry_after_request_may_have_reached_telegram(monkeypatch):
    import httpx

    posts = []

    class FakeHttpClient(_FakeClientBase):
        def post(self, url, *, json):
            posts.append(json)
            raise httpx.ReadTimeout("read timed out")

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    client = TelegramClient(bot_token="token", chat_id="@channel", max_attempts=3, retry_backoff_seconds=0)

    with pytest.raises(RuntimeError):
        client.send_message("hello")

    assert len(posts) == 1  # sendMessage is not idempotent: never resend


def test_send_message_retries_connect_errors(monkeypatch):
    import httpx

    posts = []

    class FakeHttpClient(_FakeClientBase):
        def post(self, url, *, json):
            posts.append(json)
            if len(posts) == 1:
                raise httpx.ConnectError("connection refused")
            return type(
                "R",
                (),
                {
                    "status_code": 200,
                    "raise_for_status": lambda self: None,
                    "json": lambda self: {"ok": True, "result": {"message_id": 5}},
                },
            )()

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    client = TelegramClient(bot_token="token", chat_id="@channel", max_attempts=3, retry_backoff_seconds=0)

    assert client.send_message("hello") == 5
    assert len(posts) == 2


def test_send_message_honors_retry_after_on_429(monkeypatch):
    import httpx
    import time

    sleeps = []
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

    class FakeHttpClient(_FakeClientBase):
        def post(self, url, *, json):
            posts.append(json)
            if len(posts) == 1:
                return FakeResponse(429, {"ok": False, "parameters": {"retry_after": 33}})
            return FakeResponse(200, {"ok": True, "result": {"message_id": 6}})

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    monkeypatch.setattr(time, "sleep", sleeps.append)
    client = TelegramClient(bot_token="token", chat_id="@channel", max_attempts=3, retry_backoff_seconds=1)

    assert client.send_message("hello") == 6
    assert sleeps == [33]


def test_send_message_falls_back_to_plain_text_on_markdown_parse_error(monkeypatch):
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

        def post(self, url, *, json):
            posts.append(json)
            if "parse_mode" in json:
                return FakeResponse(
                    400,
                    {"ok": False, "description": "Bad Request: can't parse entities: unmatched entity"},
                )
            return FakeResponse(200, {"ok": True, "result": {"message_id": 99}})

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    client = TelegramClient(bot_token="token", chat_id="@channel", retry_backoff_seconds=0)

    assert client.send_message("*broken markdown") == 99
    assert len(posts) == 2
    assert "parse_mode" in posts[0]
    assert "parse_mode" not in posts[1]
    assert posts[1]["text"] == "*broken markdown"


def test_send_message_sanitizes_telegram_token_in_http_errors(monkeypatch):
    import httpx

    class FakeResponse:
        status_code = 401

        def raise_for_status(self):
            request = httpx.Request("POST", "https://api.telegram.org/botSECRET_TOKEN/sendMessage")
            response = httpx.Response(401, request=request)
            raise httpx.HTTPStatusError("failed for botSECRET_TOKEN", request=request, response=response)

        def json(self):
            return {}

    class FakeHttpClient:
        def __init__(self, *, timeout):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def post(self, url, *, json):
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    client = TelegramClient(bot_token="SECRET_TOKEN", chat_id="@channel", retry_backoff_seconds=0)

    with pytest.raises(RuntimeError) as exc_info:
        client.send_message("hello")

    assert str(exc_info.value) == "Telegram API returned HTTP 401"
    assert "SECRET_TOKEN" not in str(exc_info.value)


def test_send_message_logs_request_and_response_without_bot_token(monkeypatch, caplog):
    import httpx

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": True, "result": {"message_id": 88}}

    class FakeHttpClient:
        def __init__(self, *, timeout):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def post(self, url, *, json):
            return FakeResponse()

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    client = TelegramClient(bot_token="SECRET_TOKEN", chat_id="@channel", retry_backoff_seconds=0)

    with caplog.at_level(logging.INFO, logger="telbot_agent.observability"):
        assert client.send_message("hello") == 88

    events = [json.loads(record.message) for record in caplog.records]
    assert [event["event"] for event in events] == ["telegram.request", "telegram.response"]
    assert events[0]["payload"]["chat_id"] == "@channel"
    assert events[1]["status_code"] == 200
    assert "SECRET_TOKEN" not in "\n".join(record.message for record in caplog.records)
