from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import func


ARTICLE_STATUSES = {
    "discovered",
    "extracted",
    "duplicate",
    "rejected",
    "summarized",
    "publishing",
    "published",
    "publish_failed",
}


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class FeedSource(Base, TimestampMixin):
    __tablename__ = "feed_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    url: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)

    articles: Mapped[list[Article]] = relationship(back_populates="feed_source")


class Article(Base, TimestampMixin):
    __tablename__ = "articles"
    __table_args__ = (
        UniqueConstraint("normalized_url_hash", name="uq_articles_normalized_url_hash"),
        UniqueConstraint("canonical_url_hash", name="uq_articles_canonical_url_hash"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feed_source_id: Mapped[int | None] = mapped_column(ForeignKey("feed_sources.id"))
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    original_url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str | None] = mapped_column(String(200))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    normalized_url_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_url_hash: Mapped[str | None] = mapped_column(String(64))
    title_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    extraction_diagnostics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    relevance_score: Mapped[float | None] = mapped_column(Float)
    relevance_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="discovered", index=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)

    feed_source: Mapped[FeedSource | None] = relationship(back_populates="articles")
    embedding: Mapped[ArticleEmbedding | None] = relationship(back_populates="article", uselist=False)
    summary: Mapped[Summary | None] = relationship(back_populates="article", uselist=False)
    telegram_posts: Mapped[list[TelegramPost]] = relationship(back_populates="article")


class ArticleEmbedding(Base, TimestampMixin):
    __tablename__ = "article_embeddings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False, unique=True)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(JSON, nullable=False)
    text_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    article: Mapped[Article] = relationship(back_populates="embedding")


class Summary(Base, TimestampMixin):
    __tablename__ = "summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False, unique=True)
    llm_provider_model: Mapped[str] = mapped_column(String(200), nullable=False)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(80), nullable=False)
    usage_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    article: Mapped[Article] = relationship(back_populates="summary")


class TelegramPost(Base, TimestampMixin):
    __tablename__ = "telegram_posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), nullable=False)
    telegram_channel_id: Mapped[str] = mapped_column(String(200), nullable=False)
    message_id: Mapped[int | None] = mapped_column(Integer)
    publish_status: Mapped[str] = mapped_column(String(40), nullable=False, default="pending")
    failure_reason: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    article: Mapped[Article] = relationship(back_populates="telegram_posts")
