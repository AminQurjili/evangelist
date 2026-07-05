from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

from telbot_agent.llm_provider import DEFAULT_LLM_PROVIDER_BASE_URL

DEFAULT_SUMMARY_MODEL = "deepseek/deepseek-v4-flash"
DEFAULT_RELEVANCE_MODEL = "deepseek/deepseek-v4-flash"
DEFAULT_EMBEDDING_MODEL = "openai/text-embedding-3-small"
DEFAULT_AUDIENCE = "Engineering Managers, Senior Engineering Managers, Directors and Tech leaders of Data, Data Engineering, Data Science, AI, ML, DL, Agentic AI and ML and LLM and Agentic AI OPS"
DEFAULT_AUDIENCE_PATH = Path("config/audience.yaml")
DEFAULT_KEYWORDS_PATH = Path("config/keywords.yaml")
DEFAULT_SUMMARY_PROMPT_PATH = Path("config/prompts/summarizer.yaml")
DEFAULT_RELEVANCE_PROMPT_PATH = Path("config/prompts/relevance.yaml")


@dataclass(frozen=True)
class LlmProviderServiceConfig:
    name: str
    api_key: str
    base_url: str
    model: str


@dataclass(frozen=True)
class Settings:
    database_url: str
    llm_provider_api_key: str
    telegram_bot_token: str
    telegram_channel_id: str
    llm_provider_base_url: str = DEFAULT_LLM_PROVIDER_BASE_URL
    llm_provider_summary_model: str = DEFAULT_SUMMARY_MODEL
    llm_provider_relevance_model: str = DEFAULT_RELEVANCE_MODEL
    llm_provider_embedding_model: str = DEFAULT_EMBEDDING_MODEL
    llm_provider_summary_api_key: str | None = None
    llm_provider_summary_base_url: str | None = None
    llm_provider_relevance_api_key: str | None = None
    llm_provider_relevance_base_url: str | None = None
    llm_provider_embedding_api_key: str | None = None
    llm_provider_embedding_base_url: str | None = None
    admin_username: str = "admin"
    admin_password: str = ""
    app_base_url: str = "http://localhost:8080"
    schedule_interval_hours: int = 3
    max_posts_per_run: int = 5
    relevance_mode: str = "balanced"
    feeds_path: Path = Path("config/feeds.yaml")
    audience_path: Path = DEFAULT_AUDIENCE_PATH
    keywords_path: Path = DEFAULT_KEYWORDS_PATH
    summary_prompt_path: Path = DEFAULT_SUMMARY_PROMPT_PATH
    relevance_prompt_path: Path = DEFAULT_RELEVANCE_PROMPT_PATH

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            database_url=_required_env("DATABASE_URL"),
            llm_provider_api_key=_required_env("LLM_PROVIDER_API_KEY", fallback_names=("OPENROUTER_API_KEY",)),
            telegram_bot_token=_required_env("TELEGRAM_BOT_TOKEN"),
            telegram_channel_id=_required_env("TELEGRAM_CHANNEL_ID"),
            admin_username=_required_env("ADMIN_USERNAME"),
            admin_password=_required_env("ADMIN_PASSWORD"),
            llm_provider_base_url=_optional_env(
                "LLM_PROVIDER_BASE_URL", fallback_names=("OPENROUTER_BASE_URL",)
            )
            or DEFAULT_LLM_PROVIDER_BASE_URL,
            llm_provider_summary_model=_optional_env(
                "LLM_PROVIDER_SUMMARY_MODEL", fallback_names=("OPENROUTER_SUMMARY_MODEL",)
            )
            or DEFAULT_SUMMARY_MODEL,
            llm_provider_relevance_model=_optional_env(
                "LLM_PROVIDER_RELEVANCE_MODEL", fallback_names=("OPENROUTER_RELEVANCE_MODEL",)
            )
            or DEFAULT_RELEVANCE_MODEL,
            llm_provider_embedding_model=_optional_env(
                "LLM_PROVIDER_EMBEDDING_MODEL", fallback_names=("OPENROUTER_EMBEDDING_MODEL",)
            )
            or DEFAULT_EMBEDDING_MODEL,
            llm_provider_summary_api_key=_optional_env("LLM_PROVIDER_SUMMARY_API_KEY"),
            llm_provider_summary_base_url=_optional_env("LLM_PROVIDER_SUMMARY_BASE_URL"),
            llm_provider_relevance_api_key=_optional_env("LLM_PROVIDER_RELEVANCE_API_KEY"),
            llm_provider_relevance_base_url=_optional_env("LLM_PROVIDER_RELEVANCE_BASE_URL"),
            llm_provider_embedding_api_key=_optional_env("LLM_PROVIDER_EMBEDDING_API_KEY"),
            llm_provider_embedding_base_url=_optional_env("LLM_PROVIDER_EMBEDDING_BASE_URL"),
            app_base_url=os.getenv("APP_BASE_URL", "http://localhost:8080"),
            schedule_interval_hours=_positive_int_env("SCHEDULE_INTERVAL_HOURS", 3),
            max_posts_per_run=_positive_int_env("MAX_POSTS_PER_RUN", 5),
            relevance_mode=os.getenv("RELEVANCE_MODE", "balanced"),
            feeds_path=Path(os.getenv("FEEDS_PATH", "config/feeds.yaml")),
            audience_path=Path(os.getenv("AUDIENCE_PATH", str(DEFAULT_AUDIENCE_PATH))),
            keywords_path=Path(os.getenv("KEYWORDS_PATH", str(DEFAULT_KEYWORDS_PATH))),
            summary_prompt_path=Path(os.getenv("SUMMARY_PROMPT_PATH", str(DEFAULT_SUMMARY_PROMPT_PATH))),
            relevance_prompt_path=Path(os.getenv("RELEVANCE_PROMPT_PATH", str(DEFAULT_RELEVANCE_PROMPT_PATH))),
        )

    def llm_provider_service(self, name: str) -> LlmProviderServiceConfig:
        if name == "summary":
            return LlmProviderServiceConfig(
                name=name,
                api_key=self.llm_provider_summary_api_key or self.llm_provider_api_key,
                base_url=self.llm_provider_summary_base_url or self.llm_provider_base_url,
                model=self.llm_provider_summary_model,
            )
        if name == "relevance":
            return LlmProviderServiceConfig(
                name=name,
                api_key=self.llm_provider_relevance_api_key or self.llm_provider_api_key,
                base_url=self.llm_provider_relevance_base_url or self.llm_provider_base_url,
                model=self.llm_provider_relevance_model,
            )
        if name == "embedding":
            return LlmProviderServiceConfig(
                name=name,
                api_key=self.llm_provider_embedding_api_key or self.llm_provider_api_key,
                base_url=self.llm_provider_embedding_base_url or self.llm_provider_base_url,
                model=self.llm_provider_embedding_model,
            )
        raise ValueError(f"unknown LLM provider service: {name}")


@dataclass(frozen=True)
class AudienceProfile:
    audience: str = DEFAULT_AUDIENCE
    focus: tuple[str, ...] = ()


@dataclass(frozen=True)
class KeywordRules:
    keywords: tuple[str, ...] = ()
    excluded_patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class TopicProfile:
    audience: str = DEFAULT_AUDIENCE
    focus: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    excluded_patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class SummaryPromptConfig:
    version: str
    system_template: str
    user_template: str


@dataclass(frozen=True)
class RelevancePromptConfig:
    version: str
    default_focus: str
    system_template: str
    user_template: str


def load_audience_profile(path: str | Path = DEFAULT_AUDIENCE_PATH) -> AudienceProfile:
    data = _load_yaml_like(Path(path))
    return AudienceProfile(
        audience=str(data.get("audience") or DEFAULT_AUDIENCE),
        focus=tuple(str(item) for item in data.get("focus", [])),
    )


def load_keyword_rules(path: str | Path = DEFAULT_KEYWORDS_PATH) -> KeywordRules:
    data = _load_yaml_like(Path(path))
    return KeywordRules(
        keywords=tuple(str(item).lower() for item in data.get("keywords", [])),
        excluded_patterns=tuple(str(item).lower() for item in data.get("excluded_patterns", [])),
    )


def load_topic_profile(
    audience_path: str | Path = DEFAULT_AUDIENCE_PATH,
    keywords_path: str | Path = DEFAULT_KEYWORDS_PATH,
) -> TopicProfile:
    audience = load_audience_profile(audience_path)
    rules = load_keyword_rules(keywords_path)
    return TopicProfile(
        audience=audience.audience,
        focus=audience.focus,
        keywords=rules.keywords,
        excluded_patterns=rules.excluded_patterns,
    )


def load_summary_prompt(path: str | Path = DEFAULT_SUMMARY_PROMPT_PATH) -> SummaryPromptConfig:
    data = _load_yaml_like(Path(path))
    return SummaryPromptConfig(
        version=str(data.get("version") or "summary-v1"),
        system_template=str(data["system_template"]).strip(),
        user_template=str(data["user_template"]).strip(),
    )


def load_relevance_prompt(path: str | Path = DEFAULT_RELEVANCE_PROMPT_PATH) -> RelevancePromptConfig:
    data = _load_yaml_like(Path(path))
    return RelevancePromptConfig(
        version=str(data.get("version") or "relevance-v1"),
        default_focus=str(data.get("default_focus") or "practical software engineering, AI, data and infrastructure topics"),
        system_template=str(data["system_template"]).strip(),
        user_template=str(data["user_template"]).strip(),
    )


@dataclass(frozen=True)
class FeedSource:
    name: str
    url: str
    category: str
    enabled: bool = True
    priority: int = 5
    limit: int | None = None


def load_feed_sources(path: str | Path) -> list[FeedSource]:
    data = _load_yaml_like(Path(path))
    sources = data.get("sources", [])
    return [
        FeedSource(
            name=str(source["name"]),
            url=str(source["url"]),
            category=str(source.get("category", "software-engineering")),
            enabled=_coerce_bool(source.get("enabled", True)),
            priority=int(source.get("priority", 5)),
            limit=int(source["limit"]) if source.get("limit") is not None else None,
        )
        for source in sources
    ]


def _required_env(name: str, *, fallback_names: tuple[str, ...] = ()) -> str:
    value = _optional_env(name, fallback_names=fallback_names)
    if not value:
        raise ValueError(f"{name} is required")
    return value


def _optional_env(name: str, *, fallback_names: tuple[str, ...] = ()) -> str | None:
    value = os.getenv(name)
    if value:
        return value
    for fallback_name in fallback_names:
        fallback_value = os.getenv(fallback_name)
        if fallback_value:
            return fallback_value
    return None


def _positive_int_env(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _load_yaml_like(path: Path) -> dict[str, Any]:
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        return _minimal_sources_yaml(path.read_text(encoding="utf-8"))
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(loaded, dict):
        raise ValueError(f"{path} must contain a mapping")
    return loaded


def _minimal_sources_yaml(content: str) -> dict[str, Any]:
    sources: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped == "sources:":
            continue
        if stripped.startswith("- "):
            if current is not None:
                sources.append(current)
            current = {}
            key, value = _split_yaml_pair(stripped[2:])
            current[key] = _coerce_scalar(value)
            continue
        if current is not None and ":" in stripped:
            key, value = _split_yaml_pair(stripped)
            current[key] = _coerce_scalar(value)
    if current is not None:
        sources.append(current)
    return {"sources": sources}


def _split_yaml_pair(line: str) -> tuple[str, str]:
    key, value = line.split(":", 1)
    return key.strip(), value.strip()


def _coerce_scalar(value: str) -> Any:
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    try:
        return int(value)
    except ValueError:
        return value.strip('"').strip("'")


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.lower() in {"1", "true", "yes", "on"}
    return bool(value)
