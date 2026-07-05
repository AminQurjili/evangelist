from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any

from telbot_agent.observability import log_event


DEFAULT_LLM_PROVIDER_BASE_URL = "https://openrouter.ai/api/v1"


def build_chat_payload(
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    json_response: bool = False,
    temperature: float = 0.2,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
    }
    if json_response:
        payload["response_format"] = {"type": "json_object"}
    return payload


def build_embedding_payload(*, model: str, text: str) -> dict[str, Any]:
    return {"model": model, "input": [text]}


def extract_chat_content(response: dict[str, Any]) -> str:
    try:
        content = response["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("LLM provider chat response did not include message content") from exc
    # A refusal comes back as null content; str(None) would publish "None".
    if not isinstance(content, str) or not content.strip():
        raise ValueError("LLM provider chat response did not include message content")
    return content


def extract_embedding(response: dict[str, Any]) -> list[float]:
    try:
        embedding = response["data"][0]["embedding"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("LLM provider embedding response did not include an embedding") from exc
    return [float(value) for value in embedding]


@dataclass
class LlmProviderClient:
    api_key: str
    base_url: str = DEFAULT_LLM_PROVIDER_BASE_URL
    timeout_seconds: float = 45.0
    http_referer: str | None = None
    app_title: str = "telegram-channel-agent"
    max_attempts: int = 3
    retry_backoff_seconds: float = 1.0

    _transient_statuses = {429, 500, 502, 503, 504}

    def chat_completion(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/chat/completions", payload)

    def embedding(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._post("/embeddings", payload)

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        import httpx
        import time

        url = f"{self.base_url.rstrip('/')}{path}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-Title": self.app_title,
        }
        if self.http_referer:
            headers["HTTP-Referer"] = self.http_referer
        max_attempts = max(1, self.max_attempts)
        with httpx.Client(timeout=self.timeout_seconds) as client:
            for attempt in range(1, max_attempts + 1):
                log_event("llm_provider.request", url=url, path=path, attempt=attempt, payload=payload, headers=headers)
                try:
                    response = client.post(url, json=payload, headers=headers)
                except httpx.HTTPError as exc:
                    log_event(
                        "llm_provider.error",
                        level=logging.ERROR,
                        url=url,
                        path=path,
                        attempt=attempt,
                        error=type(exc).__name__,
                    )
                    if attempt >= max_attempts:
                        raise
                    time.sleep(max(0.0, self.retry_backoff_seconds) * attempt)
                    continue
                response_body = _response_body(response)
                log_event(
                    "llm_provider.response",
                    url=url,
                    path=path,
                    attempt=attempt,
                    status_code=response.status_code,
                    response=response_body,
                )
                if response.status_code in self._transient_statuses and attempt < max_attempts:
                    time.sleep(max(0.0, self.retry_backoff_seconds) * attempt)
                    continue
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError:
                    log_event(
                        "llm_provider.error",
                        level=logging.ERROR,
                        url=url,
                        path=path,
                        attempt=attempt,
                        status_code=response.status_code,
                    )
                    raise
                return response_body
        raise RuntimeError("unreachable LLM provider retry state")


def _response_body(response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {"text": getattr(response, "text", "")}
    if isinstance(body, dict):
        return body
    return {"body": body}
