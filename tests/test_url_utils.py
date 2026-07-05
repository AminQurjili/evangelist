from telbot_agent.url_utils import normalize_title, normalize_url, stable_hash


def test_normalize_url_removes_tracking_params():
    result = normalize_url("https://Example.com/path/?utm_source=x&id=7#frag")
    assert result == "https://example.com/path/?id=7"


def test_normalize_url_removes_default_ports_and_trailing_root_slash():
    result = normalize_url("https://Example.com:443/")
    assert result == "https://example.com"


def test_stable_hash_is_deterministic():
    assert stable_hash("Article") == stable_hash("Article")
    assert stable_hash("Article") != stable_hash("Other")


def test_normalize_title_collapses_case_and_spacing():
    assert normalize_title("  Scaling   Kafka Consumers ") == "scaling kafka consumers"


def test_normalize_title_unifies_unicode_variants():
    assert normalize_title("Kafka’s “Design” — Notes") == normalize_title("Kafka's \"Design\" - Notes")
    assert normalize_title("Kafka\u00a0Consumers") == normalize_title("Kafka Consumers")
    assert normalize_title("STRASSE") == normalize_title("straße")
