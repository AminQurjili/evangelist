from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta

from telbot_agent.admin import BasicAuthCredentials, PipelineAdminService
from telbot_agent.agent import (
    AgentArticle,
    AgentRunResult,
    ArticleAgent,
    HttpFetcher,
    LlmProviderArticleAI,
    StoredArticleRecord,
    TelegramArticlePublisher,
)
from telbot_agent.config import Settings, load_feed_sources, load_relevance_prompt, load_summary_prompt, load_topic_profile
from telbot_agent.db import check_database, create_db_engine, create_session_factory, session_scope
from telbot_agent.health import create_app
from telbot_agent.llm_provider import LlmProviderClient
from telbot_agent.observability import log_event
from telbot_agent.repository import SqlAlchemyArticleRepository
from telbot_agent.scheduler import SchedulerConfig, run_forever
from telbot_agent.telegram import TelegramClient
from telbot_agent.url_utils import normalize_title, normalize_url, stable_hash


class RuntimeArticlePipeline:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.engine = create_db_engine(settings.database_url)
        self.session_factory = create_session_factory(self.engine)
        self.fetcher = HttpFetcher()
        self.summary_provider = settings.llm_provider_service("summary")
        self.relevance_provider = settings.llm_provider_service("relevance")
        self.embedding_provider = settings.llm_provider_service("embedding")
        self.summary_client = _llm_client(self.summary_provider, http_referer=settings.app_base_url)
        self.relevance_client = _llm_client(self.relevance_provider, http_referer=settings.app_base_url)
        self.embedding_client = _llm_client(self.embedding_provider, http_referer=settings.app_base_url)
        self.topics = load_topic_profile(settings.audience_path, settings.keywords_path)
        self.summary_prompt_config = load_summary_prompt(settings.summary_prompt_path)
        self.relevance_prompt_config = load_relevance_prompt(settings.relevance_prompt_path)
        self.ai = LlmProviderArticleAI(
            settings=settings,
            summary_client=self.summary_client,
            relevance_client=self.relevance_client,
            embedding_client=self.embedding_client,
            topics=self.topics,
            summary_prompt_config=self.summary_prompt_config,
            relevance_prompt_config=self.relevance_prompt_config,
        )
        self.publisher = TelegramArticlePublisher(
            client=TelegramClient(
                bot_token=settings.telegram_bot_token,
                chat_id=settings.telegram_channel_id,
            )
        )

    def run(self) -> AgentRunResult:
        log_event("runtime_pipeline.run.started", feeds_path=self.settings.feeds_path)
        feed_sources = load_feed_sources(self.settings.feeds_path)
        with session_scope(self.session_factory) as session:
            repository = SqlAlchemyArticleRepository(
                session,
                embedding_model=self.embedding_provider.model,
                summary_model=self.summary_provider.model,
                prompt_version=self.summary_prompt_config.version,
                channel_id=self.settings.telegram_channel_id,
            )
            agent = ArticleAgent(
                feed_sources=feed_sources,
                feed_fetcher=self.fetcher,
                article_fetcher=self.fetcher,
                ai=self.ai,
                publisher=self.publisher,
                repository=repository,
                now=lambda: datetime.now(UTC),
                max_posts=self.settings.max_posts_per_run,
                # Twice the schedule interval so run-duration drift cannot
                # open a blind spot between runs; dedupe absorbs the overlap.
                freshness_window=timedelta(hours=self.settings.schedule_interval_hours * 2),
                topics=self.topics,
            )
            result = agent.run()
        log_event("runtime_pipeline.run.completed", result=str(result))
        return result

    def publish_article(self, *, title: str, content: str, url: str, source: str) -> dict[str, object]:
        log_event("runtime_pipeline.manual_publish.started", title=title, url=url, source=source)
        article = self._manual_article(title=title, content=content, url=url, source=source)
        embedding = self.ai.embed(article.text)
        summary = self.ai.summarize(article)
        stored = StoredArticleRecord(
            title=article.title,
            source=article.source,
            url=article.url,
            canonical_url=article.canonical_url,
            published_at=article.published_at,
            source_priority=article.source_priority,
            category=article.category,
            normalized_url_hash=article.normalized_url_hash,
            canonical_url_hash=article.canonical_url_hash,
            title_hash=article.title_hash,
            relevance_score=1.0,
            relevance_reason="manual",
        )
        with session_scope(self.session_factory) as session:
            repository = SqlAlchemyArticleRepository(
                session,
                embedding_model=self.embedding_provider.model,
                summary_model=self.summary_provider.model,
                prompt_version=self.summary_prompt_config.version,
                channel_id=self.settings.telegram_channel_id,
            )
            repository.record_prepublish(stored, embedding, text_fingerprint=stable_hash(article.text))
            message_id = self.publisher.publish(stored, summary)
            repository.record_published(stored, embedding, summary, message_id)
        log_event("runtime_pipeline.manual_publish.completed", title=title, url=url, message_id=message_id)
        return {"summary": summary, "message_id": message_id}

    def database_metrics(self):
        with session_scope(self.session_factory) as session:
            repository = SqlAlchemyArticleRepository(session)
            return repository.database_metrics()

    def _manual_article(self, *, title: str, content: str, url: str, source: str) -> AgentArticle:
        clean_title = title.strip()
        clean_content = content.strip()
        clean_source = source.strip() or "manual"
        clean_url = url.strip() or f"manual://{stable_hash(clean_title + clean_content)}"
        normalized_url = normalize_url(clean_url)
        return AgentArticle(
            title=clean_title,
            source=clean_source,
            url=clean_url,
            canonical_url=clean_url,
            text=clean_content,
            published_at=datetime.now(UTC),
            source_priority=10,
            category="manual",
            normalized_url_hash=stable_hash(normalized_url),
            canonical_url_hash=stable_hash(normalized_url),
            title_hash=stable_hash(normalize_title(clean_title)),
        )


def _llm_client(provider, *, http_referer: str) -> LlmProviderClient:
    return LlmProviderClient(
        api_key=provider.api_key,
        base_url=provider.base_url,
        http_referer=http_referer,
    )


def build_app():
    settings = Settings.from_env()
    pipeline = RuntimeArticlePipeline(settings)
    admin_service = PipelineAdminService(pipeline=pipeline, manual_publisher=pipeline, metrics_provider=pipeline)
    return create_app(
        readiness_check=lambda: check_database(settings.database_url),
        admin_service=admin_service,
        admin_credentials=BasicAuthCredentials(
            username=settings.admin_username,
            password=settings.admin_password,
        ),
    )


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("telbot_agent.observability").setLevel(logging.INFO)


def main() -> None:
    import uvicorn

    configure_logging()
    settings = Settings.from_env()
    pipeline = RuntimeArticlePipeline(settings)
    admin_service = PipelineAdminService(pipeline=pipeline, manual_publisher=pipeline, metrics_provider=pipeline)
    app = create_app(
        readiness_check=lambda: check_database(settings.database_url),
        admin_service=admin_service,
        admin_credentials=BasicAuthCredentials(
            username=settings.admin_username,
            password=settings.admin_password,
        ),
    )
    scheduler_thread = threading.Thread(
        target=run_forever,
        kwargs={"pipeline": admin_service, "config": SchedulerConfig(settings.schedule_interval_hours)},
        daemon=True,
    )
    scheduler_thread.start()
    uvicorn.run(app, host="0.0.0.0", port=8080)


if __name__ == "__main__":
    main()
