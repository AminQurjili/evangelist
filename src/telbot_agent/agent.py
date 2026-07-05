from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol, Sequence

from telbot_agent.config import FeedSource, RelevancePromptConfig, Settings, SummaryPromptConfig, TopicProfile
from telbot_agent.dedupe import ExistingArticle, is_near_duplicate
from telbot_agent.extractor import extract_metadata_from_html, fallback_text
from telbot_agent.feed_parser import FeedEntry, parse_feed
from telbot_agent.freshness import is_recent
from telbot_agent.llm_provider import (
    LlmProviderClient,
    build_chat_payload,
    build_embedding_payload,
    extract_chat_content,
    extract_embedding,
)
from telbot_agent.observability import log_event
from telbot_agent.relevance import (
    RelevanceDecision,
    RelevancePromptInput,
    build_relevance_prompts,
    parse_relevance_response,
    passes_rule_gate,
)
from telbot_agent.summary import SummaryInput, build_summary_prompt, build_summary_system_prompt, format_telegram_message
from telbot_agent.telegram import TelegramClient
from telbot_agent.url_utils import normalize_title, normalize_url, stable_hash


@dataclass(frozen=True)
class AgentArticle:
    title: str
    source: str
    url: str
    canonical_url: str
    text: str
    published_at: datetime | None
    source_priority: int
    category: str
    normalized_url_hash: str
    canonical_url_hash: str
    title_hash: str


@dataclass(frozen=True)
class StoredArticleRecord:
    title: str
    source: str
    url: str
    canonical_url: str
    published_at: datetime | None
    source_priority: int
    category: str
    normalized_url_hash: str
    canonical_url_hash: str
    title_hash: str
    relevance_score: float
    relevance_reason: str
    topics: tuple[str, ...] = ()
    is_marketing_heavy: bool = False


@dataclass
class AgentRunResult:
    fetched_count: int = 0
    llm_count: int = 0
    published_count: int = 0
    rejected_count: int = 0
    failure_count: int = 0
    skipped_duplicate_count: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def dropped_count(self) -> int:
        return self.rejected_count + self.failure_count

    def __str__(self) -> str:
        return (
            f"published={self.published_count} "
            f"rejected={self.rejected_count} "
            f"failures={self.failure_count} "
            f"skipped={self.skipped_duplicate_count} "
            f"fetched={self.fetched_count} "
            f"llm={self.llm_count}"
        )


class FeedFetcher(Protocol):
    def fetch(self, url: str) -> str:
        ...


class ArticleFetcher(Protocol):
    def fetch(self, url: str) -> str:
        ...


class ArticleAI(Protocol):
    def embed(self, text: str) -> list[float]:
        ...

    def judge_relevance(self, article: AgentArticle) -> RelevanceDecision:
        ...

    def summarize(self, article: AgentArticle) -> str:
        ...


class ArticlePublisher(Protocol):
    def publish(self, article: StoredArticleRecord, summary: str) -> int:
        ...


class ArticleRepository(Protocol):
    def existing_articles(self) -> Sequence[ExistingArticle]:
        ...

    def record_prepublish(
        self,
        article: StoredArticleRecord,
        embedding: Sequence[float],
        text_fingerprint: str,
    ) -> None:
        ...

    def record_published(
        self,
        article: StoredArticleRecord,
        embedding: Sequence[float],
        summary: str,
        message_id: int,
    ) -> None:
        ...

    def record_rejected(self, article: StoredArticleRecord | AgentArticle | FeedEntry, reason: str) -> None:
        ...

    def record_failure(self, article: StoredArticleRecord | AgentArticle | FeedEntry | None, stage: str, reason: str) -> None:
        ...


class ArticleAgent:
    def __init__(
        self,
        *,
        feed_sources: Sequence[FeedSource],
        feed_fetcher: FeedFetcher,
        article_fetcher: ArticleFetcher,
        ai: ArticleAI,
        publisher: ArticlePublisher,
        repository: ArticleRepository,
        now,
        max_posts: int,
        freshness_window: timedelta = timedelta(hours=3),
        dedupe_threshold: float = 0.96,
        topics: TopicProfile | None = None,
    ) -> None:
        self.feed_sources = list(feed_sources)
        self.feed_fetcher = feed_fetcher
        self.article_fetcher = article_fetcher
        self.ai = ai
        self.publisher = publisher
        self.repository = repository
        self.now = now
        self.max_posts = max_posts
        self.freshness_window = freshness_window
        self.dedupe_threshold = dedupe_threshold
        self.topics = topics or TopicProfile()

    def run(self) -> AgentRunResult:
        log_event("article_agent.run.started", feed_sources=len(self.feed_sources), max_posts=self.max_posts)
        result = AgentRunResult()
        accepted: list[tuple[AgentArticle, RelevanceDecision, list[float]]] = []
        existing = list(self.repository.existing_articles())
        known_url_hashes = {
            url_hash
            for existing_article in existing
            for url_hash in (existing_article.normalized_url_hash, existing_article.canonical_url_hash)
            if url_hash
        }
        log_event("article_agent.dedupe_snapshot.loaded", existing_articles=len(existing))
        for source in self.feed_sources:
            if not source.enabled:
                log_event("article_agent.feed.skipped", source=source.name, reason="disabled")
                continue
            try:
                log_event("article_agent.feed_fetch.started", source=source.name, url=source.url)
                entries = parse_feed(self.feed_fetcher.fetch(source.url), source_name=source.name)
                log_event("article_agent.feed_fetch.completed", source=source.name, url=source.url, entries=len(entries))
            except Exception as exc:  # noqa: BLE001
                result.failure_count += 1
                result.failures.append(str(exc))
                self.repository.record_failure(None, "feed_fetch", str(exc))
                log_event("article_agent.feed_fetch.failed", source=source.name, url=source.url, error=str(exc))
                continue
            if source.limit is not None:
                entries = entries[: source.limit]
            result.fetched_count += len(entries)
            for entry in entries:
                # Cheapest check first: URLs already recorded (published,
                # rejected, or seen earlier this run) are skipped before the
                # article page is fetched or embedded.
                if stable_hash(normalize_url(entry.url)) in known_url_hashes:
                    result.skipped_duplicate_count += 1
                    log_event("article_agent.article.skipped", title=entry.title, url=entry.url, reason="already_recorded")
                    continue
                article: AgentArticle | None = None
                try:
                    article = self._prepare_article(source, entry)
                    if article is None:
                        result.rejected_count += 1
                        self.repository.record_rejected(entry, "not_recent")
                        log_event("article_agent.article.rejected", title=entry.title, url=entry.url, reason="not_recent")
                        continue
                    duplicate = is_near_duplicate(
                        normalized_url_hash=article.normalized_url_hash,
                        canonical_url_hash=article.canonical_url_hash,
                        title_hash=article.title_hash,
                        embedding=(),
                        existing_articles=existing,
                        threshold=self.dedupe_threshold,
                    )
                    if duplicate.is_duplicate:
                        result.rejected_count += 1
                        self.repository.record_rejected(article, f"duplicate:{duplicate.reason}")
                        log_event("article_agent.article.rejected", title=article.title, url=article.url, reason=f"duplicate:{duplicate.reason}")
                        continue
                    rule_gate = passes_rule_gate(
                        title=article.title,
                        text=article.text,
                        source_category=article.category,
                        keywords=self.topics.keywords,
                        excluded_patterns=self.topics.excluded_patterns,
                    )
                    if not rule_gate.allowed:
                        result.rejected_count += 1
                        self.repository.record_rejected(article, rule_gate.reason)
                        log_event("article_agent.article.rejected", title=article.title, url=article.url, reason=rule_gate.reason)
                        continue
                    log_event("article_agent.article.embedding.started", title=article.title, url=article.url)
                    embedding = self.ai.embed(article.text)
                    log_event("article_agent.article.embedding.completed", title=article.title, url=article.url)
                    duplicate = is_near_duplicate(
                        normalized_url_hash=article.normalized_url_hash,
                        canonical_url_hash=article.canonical_url_hash,
                        title_hash=article.title_hash,
                        embedding=embedding,
                        existing_articles=existing,
                        threshold=self.dedupe_threshold,
                    )
                    if duplicate.is_duplicate:
                        result.rejected_count += 1
                        self.repository.record_rejected(article, f"duplicate:{duplicate.reason}")
                        log_event("article_agent.article.rejected", title=article.title, url=article.url, reason=f"duplicate:{duplicate.reason}")
                        continue
                    result.llm_count += 1
                    log_event("article_agent.article.relevance.started", title=article.title, url=article.url)
                    decision = self.ai.judge_relevance(article)
                    if not decision.is_relevant:
                        result.rejected_count += 1
                        self.repository.record_rejected(_stored_article(article, decision), f"llm:{decision.reason}")
                        log_event(
                            "article_agent.article.rejected",
                            title=article.title,
                            url=article.url,
                            reason=f"llm:{decision.reason}",
                            score=decision.score,
                            topics=decision.topics,
                            is_marketing_heavy=decision.is_marketing_heavy,
                        )
                        continue
                    log_event(
                        "article_agent.article.accepted",
                        title=article.title,
                        url=article.url,
                        score=decision.score,
                        topics=decision.topics,
                        is_marketing_heavy=decision.is_marketing_heavy,
                    )
                    accepted.append((article, decision, embedding))
                    # Extend the in-memory snapshot so the same story seen
                    # again later in this run (other feed, repeated entry)
                    # is caught as a duplicate.
                    existing.append(
                        ExistingArticle(
                            article_id=-1,
                            normalized_url_hash=article.normalized_url_hash,
                            canonical_url_hash=article.canonical_url_hash,
                            title_hash=article.title_hash,
                            embedding=embedding,
                        )
                    )
                    known_url_hashes.update({article.normalized_url_hash, article.canonical_url_hash})
                except Exception as exc:  # noqa: BLE001 - isolate one bad article.
                    result.failure_count += 1
                    result.failures.append(str(exc))
                    self.repository.record_failure(article if article is not None else entry, "process", str(exc))
                    log_event(
                        "article_agent.article.failed",
                        title=article.title if article is not None else entry.title,
                        url=article.url if article is not None else entry.url,
                        stage="process",
                        error=str(exc),
                    )

        accepted.sort(
            key=lambda item: (
                item[1].score,
                item[0].source_priority,
                item[0].published_at or datetime.min.replace(tzinfo=UTC),
            ),
            reverse=True,
        )
        log_event("article_agent.accepted.sorted", accepted=len(accepted), max_posts=self.max_posts)
        for article, decision, embedding in accepted[: self.max_posts]:
            stored = _stored_article(article, decision)
            try:
                log_event("article_agent.article.summary.started", title=article.title, url=article.url)
                summary = self.ai.summarize(article)
                # Durable "publishing" record (with embedding) before the send:
                # if we crash after Telegram accepts the message, the next run's
                # dedupe still sees this article and cannot double-post it.
                self.repository.record_prepublish(stored, embedding, text_fingerprint=stable_hash(article.text))
                log_event("article_agent.article.publish.started", title=article.title, url=article.url)
                message_id = self.publisher.publish(stored, summary)
                self.repository.record_published(stored, embedding, summary, message_id)
                result.published_count += 1
                log_event("article_agent.article.publish.completed", title=article.title, url=article.url, message_id=message_id)
            except Exception as exc:  # noqa: BLE001
                result.failure_count += 1
                result.failures.append(str(exc))
                self.repository.record_failure(stored, "publish", str(exc))
                log_event("article_agent.article.failed", title=article.title, url=article.url, stage="publish", error=str(exc))
        log_event("article_agent.run.completed", result=str(result))
        return result

    def _prepare_article(self, source: FeedSource, entry: FeedEntry) -> AgentArticle | None:
        now = self.now()
        html = ""
        metadata = None
        published_at = entry.published_at
        if published_at is None or is_recent(published_at, now=now, window=self.freshness_window):
            html = self.article_fetcher.fetch(entry.url)
            metadata = extract_metadata_from_html(html)
            published_at = published_at or metadata.published_at
        # Articles with no date anywhere are processed (once - the dedupe
        # snapshot covers every recorded article) instead of dropped.
        if published_at is not None and not is_recent(published_at, now=now, window=self.freshness_window):
            return None
        if metadata is None:
            return None

        text = metadata.text if len(metadata.text.split()) >= 8 else fallback_text(
            entry_title=entry.title,
            entry_summary=entry.summary,
            entry_content=entry.content,
        )
        title = entry.title or metadata.title
        canonical_url = metadata.canonical_url or entry.url
        normalized_url = normalize_url(entry.url)
        normalized_canonical = normalize_url(canonical_url)
        return AgentArticle(
            title=title,
            source=source.name,
            url=entry.url,
            canonical_url=canonical_url,
            text=text,
            published_at=published_at,
            source_priority=source.priority,
            category=source.category,
            normalized_url_hash=stable_hash(normalized_url),
            canonical_url_hash=stable_hash(normalized_canonical),
            title_hash=stable_hash(normalize_title(title)),
        )


class HttpFetcher:
    _allowed_content_types = (
        "text/html",
        "text/plain",
        "text/xml",
        "application/xml",
        "application/rss+xml",
        "application/atom+xml",
    )
    _transient_statuses = {429, 500, 502, 503, 504}

    def __init__(
        self,
        *,
        timeout_seconds: float = 20.0,
        max_attempts: int = 3,
        retry_backoff_seconds: float = 1.0,
        max_response_bytes: int = 5 * 1024 * 1024,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max(1, max_attempts)
        self.retry_backoff_seconds = max(0.0, retry_backoff_seconds)
        self.max_response_bytes = max_response_bytes

    def fetch(self, url: str) -> str:
        import httpx
        import time

        headers = {"User-Agent": "telegram-channel-agent/0.1"}
        for attempt in range(1, self.max_attempts + 1):
            log_event("http_fetch.request", url=url, attempt=attempt, headers=headers)
            try:
                with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=self.timeout_seconds) as response:
                    if response.status_code in self._transient_statuses and attempt < self.max_attempts:
                        log_event("http_fetch.response", url=url, attempt=attempt, status_code=response.status_code, transient=True)
                    else:
                        response.raise_for_status()
                        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                        if content_type and content_type not in self._allowed_content_types:
                            log_event("http_fetch.unsupported_content_type", url=url, content_type=content_type, status_code=response.status_code)
                            raise ValueError(f"Unsupported content type: {content_type}")
                        body = self._read_capped(response, url)
                        log_event(
                            "http_fetch.response",
                            url=url,
                            attempt=attempt,
                            status_code=response.status_code,
                            content_type=content_type,
                            response_bytes=len(body),
                        )
                        return body.decode(response.encoding or "utf-8", errors="replace")
            except httpx.HTTPStatusError:
                raise
            except httpx.HTTPError as exc:
                log_event("http_fetch.error", url=url, attempt=attempt, error=type(exc).__name__)
                if attempt == self.max_attempts:
                    raise
            time.sleep(self.retry_backoff_seconds * attempt)
        raise RuntimeError("unreachable fetch retry state")

    def _read_capped(self, response, url: str) -> bytes:
        # Streamed with a size cap so a huge "feed" cannot OOM the process.
        received = 0
        chunks: list[bytes] = []
        for chunk in response.iter_bytes():
            received += len(chunk)
            if received > self.max_response_bytes:
                log_event("http_fetch.response_too_large", url=url, limit_bytes=self.max_response_bytes)
                raise ValueError(f"Response exceeded {self.max_response_bytes} bytes")
            chunks.append(chunk)
        return b"".join(chunks)


class LlmProviderArticleAI:
    def __init__(
        self,
        *,
        settings: Settings,
        summary_client: LlmProviderClient,
        relevance_client: LlmProviderClient,
        embedding_client: LlmProviderClient,
        topics: TopicProfile | None = None,
        summary_prompt_config: SummaryPromptConfig | None = None,
        relevance_prompt_config: RelevancePromptConfig | None = None,
    ) -> None:
        self.settings = settings
        self.summary_service = settings.llm_provider_service("summary")
        self.relevance_service = settings.llm_provider_service("relevance")
        self.embedding_service = settings.llm_provider_service("embedding")
        self.summary_client = summary_client
        self.relevance_client = relevance_client
        self.embedding_client = embedding_client
        self.topics = topics or TopicProfile()
        self.summary_prompt_config = summary_prompt_config
        self.relevance_prompt_config = relevance_prompt_config

    def embed(self, text: str) -> list[float]:
        payload = build_embedding_payload(model=self.embedding_service.model, text=text[:8000])
        return extract_embedding(self.embedding_client.embedding(payload))

    def judge_relevance(self, article: AgentArticle) -> RelevanceDecision:
        system_prompt, user_prompt = build_relevance_prompts(
            RelevancePromptInput(
                title=article.title,
                source=article.source,
                text=article.text[:6000],
            ),
            audience=self.topics.audience,
            focus=self.topics.focus,
            prompt_config=self.relevance_prompt_config,
        )
        payload = build_chat_payload(
            model=self.relevance_service.model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_response=True,
        )
        return parse_relevance_response(extract_chat_content(self.relevance_client.chat_completion(payload)))

    def summarize(self, article: AgentArticle) -> str:
        prompt = build_summary_prompt(
            SummaryInput(
                title=article.title,
                source=article.source,
                url=article.url,
                text=article.text[:9000],
            ),
            audience=self.topics.audience,
            focus=self.topics.focus,
            prompt_config=self.summary_prompt_config,
        )
        payload = build_chat_payload(
            model=self.summary_service.model,
            system_prompt=build_summary_system_prompt(
                self.summary_prompt_config,
                audience=self.topics.audience,
            ),
            user_prompt=prompt,
        )
        return extract_chat_content(self.summary_client.chat_completion(payload)).strip()


class TelegramArticlePublisher:
    def __init__(self, *, client: TelegramClient) -> None:
        self.client = client

    def publish(self, article: StoredArticleRecord, summary: str) -> int:
        message = format_telegram_message(title=article.title, source=article.source, url=article.url, summary=summary)
        return self.client.send_message(message)


def _stored_article(article: AgentArticle, decision: RelevanceDecision) -> StoredArticleRecord:
    return StoredArticleRecord(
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
        relevance_score=decision.score,
        relevance_reason=decision.reason,
        topics=tuple(decision.topics),
        is_marketing_heavy=decision.is_marketing_heavy,
    )
