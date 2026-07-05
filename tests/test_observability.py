import json
import logging

from telbot_agent.observability import log_event, sanitize_for_log


def test_sanitize_for_log_redacts_secret_fields_and_truncates_large_values():
    payload = sanitize_for_log(
        {
            "api_key": "secret-key",
            "headers": {"Authorization": "Bearer secret-key"},
            "body": "x" * 5000,
        },
        max_string_length=20,
    )

    assert payload["api_key"] == "[REDACTED]"
    assert payload["headers"]["Authorization"] == "[REDACTED]"
    assert payload["body"] == "x" * 20 + "...[truncated]"


def test_log_event_emits_json_record_with_event_name(caplog):
    with caplog.at_level(logging.INFO, logger="telbot_agent.observability"):
        log_event("pipeline.started", trigger="manual", password="secret")

    body = json.loads(caplog.records[-1].message)
    assert body["event"] == "pipeline.started"
    assert body["trigger"] == "manual"
    assert body["password"] == "[REDACTED]"
