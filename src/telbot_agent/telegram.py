from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from telbot_agent.observability import log_event


def build_send_message_payload(*, chat_id: str, text: str) -> dict[str, Any]:
    return {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": False,
    }


def extract_message_id(response: dict[str, Any]) -> int:
    if not response.get("ok"):
        raise ValueError("Telegram response was not ok")
    try:
        return int(response["result"]["message_id"])
    except (KeyError, TypeError) as exc:
        raise ValueError("Telegram response did not include message_id") from exc


@dataclass
class TelegramClient:
    bot_token: str
    chat_id: str
    timeout_seconds: float = 30.0
    max_attempts: int = 3
    retry_backoff_seconds: float = 1.0

    _transient_statuses = {429, 500, 502, 503, 504}

    def send_message(self, text: str) -> int:
        import httpx
        import time

        payload = build_send_message_payload(chat_id=self.chat_id, text=text)
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        log_url = "https://api.telegram.org/bot[REDACTED]/sendMessage"
        with httpx.Client(timeout=self.timeout_seconds) as client:
            for attempt in range(1, max(1, self.max_attempts) + 1):
                log_event("telegram.request", url=log_url, attempt=attempt, payload=payload)
                try:
                    response = client.post(url, json=payload)
                except httpx.HTTPError as exc:
                    log_event("telegram.error", level=logging.ERROR, url=log_url, attempt=attempt, error=type(exc).__name__)
                    # sendMessage is not idempotent: only resend when the
                    # request definitely never reached Telegram. A read
                    # timeout may mean the message was already posted.
                    connect_failure = isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout)
                    if not connect_failure or attempt >= self.max_attempts:
                        raise RuntimeError("Telegram API request failed") from None
                    time.sleep(max(0.0, self.retry_backoff_seconds) * attempt)
                    continue
                response_body = _response_body(response)
                log_event(
                    "telegram.response",
                    url=log_url,
                    attempt=attempt,
                    status_code=response.status_code,
                    response=response_body,
                )
                if response.status_code in self._transient_statuses and attempt < self.max_attempts:
                    delay = max(0.0, self.retry_backoff_seconds) * attempt
                    if response.status_code == 429:
                        retry_after = _retry_after_seconds(response_body, response)
                        if retry_after is not None:
                            delay = min(retry_after, 60.0)
                    time.sleep(delay)
                    continue
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    status_code = exc.response.status_code if exc.response is not None else response.status_code
                    if _is_parse_error(status_code, response_body) and "parse_mode" in payload:
                        # Broken Markdown must not drop the article: send it
                        # once more as plain text.
                        log_event("telegram.plain_text_fallback", url=log_url, attempt=attempt)
                        return self._send_plain_text(client, url, log_url, payload)
                    log_event("telegram.error", level=logging.ERROR, url=log_url, attempt=attempt, status_code=status_code)
                    raise RuntimeError(f"Telegram API returned HTTP {status_code}") from None
                return extract_message_id(response_body)
        raise RuntimeError("unreachable Telegram retry state")

    def _send_plain_text(self, client, url: str, log_url: str, payload: dict[str, Any]) -> int:
        import httpx

        plain_payload = {key: value for key, value in payload.items() if key != "parse_mode"}
        try:
            response = client.post(url, json=plain_payload)
            response_body = _response_body(response)
            log_event(
                "telegram.response",
                url=log_url,
                attempt="plain_text_fallback",
                status_code=response.status_code,
                response=response_body,
            )
            response.raise_for_status()
        except httpx.HTTPError:
            log_event("telegram.error", level=logging.ERROR, url=log_url, attempt="plain_text_fallback")
            raise RuntimeError("Telegram plain-text fallback failed") from None
        return extract_message_id(response_body)


def _retry_after_seconds(response_body: dict[str, Any], response) -> float | None:
    parameters = response_body.get("parameters")
    if isinstance(parameters, dict):
        try:
            return float(parameters["retry_after"])
        except (KeyError, TypeError, ValueError):
            pass
    headers = getattr(response, "headers", None)
    if headers is not None:
        try:
            return float(headers.get("Retry-After", ""))
        except (TypeError, ValueError):
            return None
    return None


def _is_parse_error(status_code: int, response_body: dict[str, Any]) -> bool:
    description = str(response_body.get("description", "")).lower()
    return status_code == 400 and "can't parse entities" in description


def _response_body(response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {"text": getattr(response, "text", "")}
    if isinstance(body, dict):
        return body
    return {"body": body}
