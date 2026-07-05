from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
import json
import logging
from typing import Any


LOGGER = logging.getLogger("telbot_agent.observability")
REDACTED = "[REDACTED]"
TRUNCATED = "...[truncated]"
SENSITIVE_KEY_PARTS = (
    "authorization",
    "apikey",
    "password",
    "secret",
)


def log_event(event: str, *, level: int = logging.INFO, **fields: Any) -> None:
    body = {"event": event}
    body.update(sanitize_for_log(fields))
    LOGGER.log(level, json.dumps(body, sort_keys=True, separators=(",", ":")))


def sanitize_for_log(
    value: Any,
    *,
    max_string_length: int = 4000,
    max_items: int = 50,
    _depth: int = 0,
) -> Any:
    if _depth > 6:
        return _truncate(repr(value), max_string_length)
    if is_dataclass(value) and not isinstance(value, type):
        value = asdict(value)
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for key, item in list(value.items())[:max_items]:
            key_text = str(key)
            if _is_sensitive_key(key_text):
                sanitized[key_text] = REDACTED
            else:
                sanitized[key_text] = sanitize_for_log(
                    item,
                    max_string_length=max_string_length,
                    max_items=max_items,
                    _depth=_depth + 1,
                )
        if len(value) > max_items:
            sanitized["_truncated_items"] = len(value) - max_items
        return sanitized
    if isinstance(value, str):
        return _truncate(value, max_string_length)
    if isinstance(value, bytes):
        return f"<bytes:{len(value)}>"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray):
        items = [
            sanitize_for_log(
                item,
                max_string_length=max_string_length,
                max_items=max_items,
                _depth=_depth + 1,
            )
            for item in list(value)[:max_items]
        ]
        if len(value) > max_items:
            items.append({"_truncated_items": len(value) - max_items})
        return items
    if value is None or isinstance(value, bool | int | float):
        return value
    return _truncate(str(value), max_string_length)


def _is_sensitive_key(key: str) -> bool:
    normalized = key.lower().replace("-", "_")
    return (
        normalized in {"api_key", "token", "bot_token"}
        or normalized.endswith("_api_key")
        or normalized.endswith("_token")
        or any(part in normalized for part in SENSITIVE_KEY_PARTS)
    )


def _truncate(value: str, max_string_length: int) -> str:
    if len(value) <= max_string_length:
        return value
    return value[:max_string_length] + TRUNCATED
