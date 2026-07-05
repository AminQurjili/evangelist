import logging

from telbot_agent.main import configure_logging


def test_configure_logging_keeps_httpx_request_urls_out_of_info_logs():
    logging.getLogger("httpx").setLevel(logging.INFO)

    configure_logging()

    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("telbot_agent.observability").getEffectiveLevel() <= logging.INFO
