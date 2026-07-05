from pathlib import Path

import pytest

from telbot_agent.config import (
    DEFAULT_AUDIENCE,
    DEFAULT_LLM_PROVIDER_BASE_URL,
    Settings,
    TopicProfile,
    load_feed_sources,
    load_keyword_rules,
    load_topic_profile,
)


def test_settings_load_defaults_from_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://bot:bot@postgres:5432/bot")
    monkeypatch.setenv("LLM_PROVIDER_API_KEY", "key")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "@channel")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")

    settings = Settings.from_env()

    assert settings.database_url == "postgresql+psycopg://bot:bot@postgres:5432/bot"
    assert settings.llm_provider_api_key == "key"
    assert settings.llm_provider_base_url == DEFAULT_LLM_PROVIDER_BASE_URL
    assert settings.telegram_bot_token == "token"
    assert settings.telegram_channel_id == "@channel"
    assert settings.admin_username == "admin"
    assert settings.admin_password == "secret"
    assert settings.llm_provider_summary_model == "deepseek/deepseek-v4-flash"
    assert settings.llm_provider_relevance_model == "deepseek/deepseek-v4-flash"
    assert settings.llm_provider_service("summary").api_key == "key"
    assert settings.llm_provider_service("summary").base_url == DEFAULT_LLM_PROVIDER_BASE_URL
    assert settings.schedule_interval_hours == 3
    assert settings.max_posts_per_run == 5
    assert settings.relevance_mode == "balanced"


def test_settings_override_optional_values(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://bot:bot@postgres:5432/bot")
    monkeypatch.setenv("LLM_PROVIDER_API_KEY", "key")
    monkeypatch.setenv("LLM_PROVIDER_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_PROVIDER_SUMMARY_MODEL", "openai/gpt-4o-mini")
    monkeypatch.setenv("LLM_PROVIDER_RELEVANCE_MODEL", "google/gemini-flash-1.5")
    monkeypatch.setenv("LLM_PROVIDER_EMBEDDING_MODEL", "openai/text-embedding-3-small")
    monkeypatch.setenv("LLM_PROVIDER_SUMMARY_API_KEY", "summary-key")
    monkeypatch.setenv("LLM_PROVIDER_SUMMARY_BASE_URL", "https://summary.example.com/v1")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "@channel")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")
    monkeypatch.setenv("SCHEDULE_INTERVAL_HOURS", "6")
    monkeypatch.setenv("MAX_POSTS_PER_RUN", "3")

    settings = Settings.from_env()

    assert settings.llm_provider_summary_model == "openai/gpt-4o-mini"
    assert settings.llm_provider_relevance_model == "google/gemini-flash-1.5"
    assert settings.llm_provider_embedding_model == "openai/text-embedding-3-small"
    assert settings.llm_provider_service("summary").api_key == "summary-key"
    assert settings.llm_provider_service("summary").base_url == "https://summary.example.com/v1"
    assert settings.llm_provider_service("summary").model == "openai/gpt-4o-mini"
    assert settings.llm_provider_service("relevance").api_key == "key"
    assert settings.llm_provider_service("relevance").base_url == "https://llm.example.com/v1"
    assert settings.schedule_interval_hours == 6
    assert settings.max_posts_per_run == 3


def test_settings_reject_invalid_limits(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://bot:bot@postgres:5432/bot")
    monkeypatch.setenv("LLM_PROVIDER_API_KEY", "key")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "@channel")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "secret")
    monkeypatch.setenv("MAX_POSTS_PER_RUN", "0")

    with pytest.raises(ValueError, match="MAX_POSTS_PER_RUN"):
        Settings.from_env()


def test_load_feed_sources_reads_yaml_like_config(tmp_path):
    feeds_file = tmp_path / "feeds.yaml"
    feeds_file.write_text(
        """
sources:
  - name: Uber Engineering
    url: https://www.uber.com/blog/engineering/rss/
    category: software-engineering
    enabled: true
    priority: 10
  - name: Candidate Without RSS
    url: https://example.com/blog
    category: candidates
    enabled: false
    priority: 1
""".strip(),
        encoding="utf-8",
    )

    sources = load_feed_sources(feeds_file)

    assert len(sources) == 2
    assert sources[0].name == "Uber Engineering"
    assert sources[0].enabled is True
    assert sources[0].priority == 10
    assert sources[1].enabled is False


def test_load_topic_profile_reads_split_audience_and_keyword_configs(tmp_path):
    audience_file = tmp_path / "audience.yaml"
    audience_file.write_text(
        """
audience: platform engineers
focus:
  - data engineering
  - observability
""".strip(),
        encoding="utf-8",
    )
    keywords_file = tmp_path / "keywords.yaml"
    keywords_file.write_text(
        """
keywords:
  - Irrigation
  - kafka
excluded_patterns:
  - Webinar
""".strip(),
        encoding="utf-8",
    )

    profile = load_topic_profile(audience_file, keywords_file)

    assert profile == TopicProfile(
        audience="platform engineers",
        focus=("data engineering", "observability"),
        keywords=("irrigation", "kafka"),
        excluded_patterns=("webinar",),
    )


def test_load_topic_profile_defaults_when_section_missing(tmp_path):
    audience_file = tmp_path / "audience.yaml"
    keywords_file = tmp_path / "keywords.yaml"
    audience_file.write_text("", encoding="utf-8")
    keywords_file.write_text("", encoding="utf-8")

    profile = load_topic_profile(audience_file, keywords_file)

    assert profile.audience == DEFAULT_AUDIENCE
    assert profile.focus == ()
    assert profile.keywords == ()
    assert profile.excluded_patterns == ()


def test_default_feed_config_defines_topic_profile():
    profile = load_topic_profile("config/audience.yaml", "config/keywords.yaml")

    assert profile.audience == "software engineers, tech managers and tech evangelists"
    assert profile.focus
    assert "ai agent" in profile.keywords
    assert "webinar" in profile.excluded_patterns


def test_default_keyword_config_contains_rule_gate_terms():
    rules = load_keyword_rules("config/keywords.yaml")

    assert "ai agent" in rules.keywords
    assert "webinar" in rules.excluded_patterns


def test_default_feed_config_includes_requested_sources():
    sources = {source.name: source for source in load_feed_sources("config/feeds.yaml")}

    expected_urls = {
        "Stripe Blog": "https://stripe.com/blog/feed.rss",
        "HashiCorp Blog": "https://www.hashicorp.com/blog/feed.xml",
        "Cloudflare Blog": "https://blog.cloudflare.com/rss/",
        "Kubernetes Blog": "https://kubernetes.io/feed.xml",
        "DigitalOcean Community Tutorials": "https://www.digitalocean.com/rss/community/tutorials.atom",
        "GitHub Engineering": "https://github.blog/engineering/feed/",
    }

    for name, url in expected_urls.items():
        assert sources[name].url == url
        assert sources[name].enabled is True


def test_env_example_documents_runtime_variables():
    content = Path(".env.example").read_text(encoding="utf-8")
    names = {
        line.split("=", 1)[0]
        for line in content.splitlines()
        if line and not line.startswith("#") and "=" in line
    }

    assert {
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
        "DATABASE_URL",
        "LLM_PROVIDER_API_KEY",
        "LLM_PROVIDER_BASE_URL",
        "LLM_PROVIDER_SUMMARY_MODEL",
        "LLM_PROVIDER_RELEVANCE_MODEL",
        "LLM_PROVIDER_EMBEDDING_MODEL",
        "LLM_PROVIDER_SUMMARY_API_KEY",
        "LLM_PROVIDER_SUMMARY_BASE_URL",
        "LLM_PROVIDER_RELEVANCE_API_KEY",
        "LLM_PROVIDER_RELEVANCE_BASE_URL",
        "LLM_PROVIDER_EMBEDDING_API_KEY",
        "LLM_PROVIDER_EMBEDDING_BASE_URL",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHANNEL_ID",
        "ADMIN_USERNAME",
        "ADMIN_PASSWORD",
        "APP_BASE_URL",
        "SCHEDULE_INTERVAL_HOURS",
        "MAX_POSTS_PER_RUN",
        "RELEVANCE_MODE",
        "FEEDS_PATH",
        "AUDIENCE_PATH",
        "KEYWORDS_PATH",
        "SUMMARY_PROMPT_PATH",
        "RELEVANCE_PROMPT_PATH",
    }.issubset(names)
    assert "OPENROUTER_API_KEY" not in names


def test_env_example_uses_non_secret_placeholders():
    content = Path(".env.example").read_text(encoding="utf-8")

    assert "sk-or-v1-" not in content
    assert "123456789:" not in content
    assert "ADMIN_USERNAME=admin" not in content
