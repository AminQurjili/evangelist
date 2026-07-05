from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session

from telbot_agent.agent import AgentArticle, StoredArticleRecord
from telbot_agent.admin import AdminDatabaseMetrics
from telbot_agent.dedupe import ExistingArticle
from telbot_agent.feed_parser import FeedEntry
from telbot_agent.models import Article, ArticleEmbedding, Summary, TelegramPost
from telbot_agent.observability import log_event
from telbot_agent.url_utils import normalize_title, normalize_url, stable_hash


# Articles that were (possibly) sent to Telegram must never be downgraded:
# the same feed entry shows up again on later runs as "not_recent" or
# "duplicate" and previously flipped published rows back to rejected.
_PROTECTED_STATUSES = {"publishing", "published"}

# URL/title hashes dedupe against the full history, but embeddings are only
# loaded for recent articles so memory does not grow without bound.
EMBEDDING_DEDUPE_WINDOW = timedelta(days=90)


class SqlAlchemyArticleRepository:
    def __init__(
        self,
        session: Session,
        *,
        embedding_model: str = "unknown",
        summary_model: str = "unknown",
        prompt_version: str = "unknown",
        channel_id: str = "",
    ) -> None:
        self.session = session
        self.embedding_model = embedding_model
        self.summary_model = summary_model
        self.prompt_version = prompt_version
        self.channel_id = channel_id

    def existing_articles(self) -> list[ExistingArticle]:
        cutoff = datetime.now(UTC) - EMBEDDING_DEDUPE_WINDOW
        rows = (
            self.session.query(Article, ArticleEmbedding)
            .outerjoin(
                ArticleEmbedding,
                (ArticleEmbedding.article_id == Article.id) & (Article.created_at >= cutoff),
            )
            .all()
        )
        log_event("repository.existing_articles.completed", count=len(rows))
        return [
            ExistingArticle(
                article_id=article.id,
                normalized_url_hash=article.normalized_url_hash,
                canonical_url_hash=article.canonical_url_hash or "",
                title_hash=article.title_hash,
                embedding=embedding.embedding if embedding is not None else (),
            )
            for article, embedding in rows
        ]

    def record_prepublish(
        self,
        article: StoredArticleRecord,
        embedding: Sequence[float],
        text_fingerprint: str,
    ) -> None:
        log_event("repository.record_prepublish.started", title=article.title, url=article.url)
        with self._durable_write():
            model = self._article_model(article)
            model.status = "publishing"
            model.relevance_score = article.relevance_score
            model.relevance_reason = article.relevance_reason
            self.session.add(model)
            self.session.flush()
            if model.embedding is None:
                self.session.add(
                    ArticleEmbedding(
                        article_id=model.id,
                        embedding_model=self.embedding_model,
                        embedding=[float(value) for value in embedding],
                        text_fingerprint=text_fingerprint,
                    )
                )
        log_event("repository.record_prepublish.completed", article_id=model.id, url=article.url)

    def record_published(
        self,
        article: StoredArticleRecord,
        embedding: Sequence[float],
        summary: str,
        message_id: int,
    ) -> None:
        log_event("repository.record_published.started", title=article.title, url=article.url, message_id=message_id)
        with self._durable_write():
            model = self._article_model(article)
            model.status = "published"
            model.relevance_score = article.relevance_score
            model.relevance_reason = article.relevance_reason
            self.session.add(model)
            self.session.flush()
            if model.embedding is None:
                self.session.add(
                    ArticleEmbedding(
                        article_id=model.id,
                        embedding_model=self.embedding_model,
                        embedding=[float(value) for value in embedding],
                        text_fingerprint=stable_hash(summary),
                    )
                )
            if model.summary is None:
                self.session.add(
                    Summary(
                        article_id=model.id,
                        llm_provider_model=self.summary_model,
                        summary_text=summary,
                        prompt_version=self.prompt_version,
                        usage_metadata={},
                    )
                )
            self.session.add(
                TelegramPost(
                    article_id=model.id,
                    telegram_channel_id=self.channel_id,
                    message_id=message_id,
                    publish_status="published",
                    published_at=datetime.now(UTC),
                    retry_count=0,
                )
            )
        log_event("repository.record_published.completed", article_id=model.id, url=article.url, message_id=message_id)

    def record_rejected(self, article: StoredArticleRecord | AgentArticle | FeedEntry, reason: str) -> None:
        log_event("repository.record_rejected.started", reason=reason, article=_article_log_fields(article))
        with self._durable_write():
            model = self._article_model(article)
            if model.status in _PROTECTED_STATUSES:
                log_event("repository.record_rejected.skipped", article_id=model.id, reason=reason, status=model.status)
                return
            model.status = "rejected"
            model.last_error = reason
            score = getattr(article, "relevance_score", None)
            if score is not None:
                model.relevance_score = score
                model.relevance_reason = getattr(article, "relevance_reason", None)
            self.session.add(model)
        log_event("repository.record_rejected.completed", article_id=model.id, reason=reason)

    def record_failure(self, article: StoredArticleRecord | AgentArticle | FeedEntry | None, stage: str, reason: str) -> None:
        log_event("repository.record_failure.started", stage=stage, reason=reason, article=_article_log_fields(article))
        if article is None:
            log_event("repository.record_failure.skipped", stage=stage, reason=reason)
            return
        with self._durable_write():
            model = self._article_model(article)
            # "publishing" may still legitimately become publish_failed in
            # the same run, so only fully published rows are protected here.
            if model.status == "published":
                log_event("repository.record_failure.skipped", article_id=model.id, stage=stage, status=model.status)
                return
            model.last_error = f"{stage}: {reason}"
            model.retry_count += 1
            self.session.add(model)
            if stage == "publish":
                model.status = "publish_failed"
                self.session.flush()
                self.session.add(
                    TelegramPost(
                        article_id=model.id,
                        telegram_channel_id=self.channel_id,
                        publish_status="publish_failed",
                        failure_reason=reason,
                        retry_count=model.retry_count,
                    )
                )
        log_event("repository.record_failure.completed", article_id=model.id, stage=stage, retry_count=model.retry_count)

    def database_metrics(self) -> AdminDatabaseMetrics:
        status_counts = {
            status: int(count)
            for status, count in self.session.query(Article.status, func.count(Article.id)).group_by(Article.status).all()
        }
        latest_created = self.session.query(func.max(Article.created_at)).scalar()
        metrics = AdminDatabaseMetrics(
            articles_total=int(self.session.query(func.count(Article.id)).scalar() or 0),
            articles_rejected=status_counts.get("rejected", 0),
            articles_published=status_counts.get("published", 0),
            articles_publish_failed=status_counts.get("publish_failed", 0),
            summaries_total=int(self.session.query(func.count(Summary.id)).scalar() or 0),
            telegram_posts_total=int(self.session.query(func.count(TelegramPost.id)).scalar() or 0),
            latest_article_created_at=latest_created.isoformat() if latest_created is not None else None,
            articles_by_status=status_counts,
        )
        log_event("repository.database_metrics.completed", metrics=metrics)
        return metrics

    @contextmanager
    def _durable_write(self) -> Iterator[None]:
        # Each record commits on its own so a crash (or one bad write)
        # cannot roll back Telegram posts that already went out, and a
        # failed flush cannot poison the session for later records.
        try:
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def _article_model(self, article: StoredArticleRecord | AgentArticle | FeedEntry) -> Article:
        fields = _article_fields(article)
        existing = (
            self.session.query(Article)
            .filter(Article.normalized_url_hash == fields["normalized_url_hash"])
            .one_or_none()
        )
        if existing is not None:
            return existing
        return Article(
            source_name=fields["source_name"],
            original_url=fields["original_url"],
            canonical_url=fields["canonical_url"],
            title=fields["title"],
            published_at=fields["published_at"],
            normalized_url_hash=fields["normalized_url_hash"],
            canonical_url_hash=fields["canonical_url_hash"],
            title_hash=fields["title_hash"],
            extraction_diagnostics=fields["extraction_diagnostics"],
            status="discovered",
            retry_count=0,
        )


def _article_fields(article: StoredArticleRecord | AgentArticle | FeedEntry) -> dict[str, object]:
    if isinstance(article, FeedEntry):
        normalized_url = normalize_url(article.url)
        title = article.title
        return {
            "source_name": article.source_name,
            "original_url": article.url,
            "canonical_url": article.url,
            "title": title,
            "published_at": article.published_at,
            "normalized_url_hash": stable_hash(normalized_url),
            "canonical_url_hash": stable_hash(normalized_url),
            "title_hash": stable_hash(normalize_title(title)),
            "extraction_diagnostics": {},
        }
    return {
        "source_name": article.source,
        "original_url": article.url,
        "canonical_url": article.canonical_url,
        "title": article.title,
        "published_at": article.published_at,
        "normalized_url_hash": article.normalized_url_hash,
        "canonical_url_hash": article.canonical_url_hash,
        "title_hash": article.title_hash,
        "extraction_diagnostics": _decision_diagnostics(article),
    }


def _decision_diagnostics(article: StoredArticleRecord | AgentArticle) -> dict[str, object]:
    topics = list(getattr(article, "topics", ()) or ())
    is_marketing_heavy = bool(getattr(article, "is_marketing_heavy", False))
    if not topics and not is_marketing_heavy:
        return {}
    return {"topics": topics, "is_marketing_heavy": is_marketing_heavy}


def _article_log_fields(article: StoredArticleRecord | AgentArticle | FeedEntry | None) -> dict[str, object] | None:
    if article is None:
        return None
    return {
        "title": getattr(article, "title", ""),
        "url": getattr(article, "url", ""),
        "source": getattr(article, "source", getattr(article, "source_name", "")),
    }
