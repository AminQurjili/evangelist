from datetime import UTC, datetime

import pytest

from telbot_agent.agent import ArticleAgent, AgentRunResult
from telbot_agent.agent import HttpFetcher
from telbot_agent.config import FeedSource
from telbot_agent.relevance import RelevanceDecision


class FakeFeedFetcher:
    def fetch(self, url):
        return """
<rss version="2.0">
  <channel>
    <item>
      <title>Recent Article</title>
      <link>https://example.com/recent</link>
      <pubDate>Thu, 02 Jul 2026 10:30:00 GMT</pubDate>
      <description>Distributed systems and retries.</description>
    </item>
    <item>
      <title>Old Article</title>
      <link>https://example.com/old</link>
      <pubDate>Thu, 02 Jul 2026 06:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""


class FakeMetadataFallbackFeedFetcher:
    def fetch(self, url):
        return """
<rss version="2.0">
  <channel>
    <item>
      <title>No Feed Date</title>
      <link>https://example.com/no-feed-date</link>
      <description>Agentic coding tools.</description>
    </item>
  </channel>
</rss>
"""


class FakeArticleFetcher:
    def fetch(self, url):
        return """
<html>
  <head>
    <meta property="og:title" content="Recent Article">
    <meta property="article:published_time" content="2026-07-02T10:45:00Z">
    <link rel="canonical" href="https://example.com/recent">
  </head>
  <body><article><p>Distributed systems retries observability testing architecture pipeline data.</p></article></body>
</html>
"""


class FakeAI:
    def embed(self, text):
        return [1.0, 0.0]

    def judge_relevance(self, article):
        return RelevanceDecision(True, 0.9, "technical", ["software-engineering"], False)

    def summarize(self, article):
        return f"Educational summary for {article.title}."


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, article, summary):
        self.published.append((article.title, summary))
        return len(self.published)


class FakeRepository:
    def __init__(self):
        self.existing = []
        self.published = []
        self.rejected = []
        self.rejected_records = []
        self.failures = []
        self.prepublished = []

    def existing_articles(self):
        return self.existing

    def record_prepublish(self, article, embedding, text_fingerprint):
        self.prepublished.append((article.title, text_fingerprint))

    def record_published(self, article, embedding, summary, message_id):
        self.published.append(
            {
                "title": article.title,
                "summary": summary,
                "message_id": message_id,
                "stored_text": getattr(article, "text", None),
            }
        )

    def record_rejected(self, article, reason):
        self.rejected.append((article.title, reason))
        self.rejected_records.append(article)

    def record_failure(self, article, stage, reason):
        self.failures.append((article.title if article else None, stage, reason))


def _source():
    return FeedSource(
        name="Example Engineering",
        url="https://example.com/feed",
        category="software-engineering",
        enabled=True,
        priority=5,
    )


def test_agent_processes_recent_articles_and_does_not_store_full_text():
    repository = FakeRepository()
    publisher = FakePublisher()
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=FakeFeedFetcher(),
        article_fetcher=FakeArticleFetcher(),
        ai=FakeAI(),
        publisher=publisher,
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    result = agent.run()

    assert isinstance(result, AgentRunResult)
    assert result.published_count == 1
    assert publisher.published == [("Recent Article", "Educational summary for Recent Article.")]
    assert repository.published[0]["stored_text"] is None
    assert ("Old Article", "not_recent") in repository.rejected
    assert result.fetched_count == 2
    assert result.llm_count == 1
    assert result.dropped_count == 1


def test_agent_isolates_article_fetch_failures():
    class TwoItemFeedFetcher:
        def fetch(self, url):
            return """
<rss version="2.0">
  <channel>
    <item>
      <title>Bad Article</title>
      <link>https://example.com/bad</link>
      <pubDate>Thu, 02 Jul 2026 10:30:00 GMT</pubDate>
    </item>
    <item>
      <title>Recent Article</title>
      <link>https://example.com/recent</link>
      <pubDate>Thu, 02 Jul 2026 10:30:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

    class ExplodingArticleFetcher:
        def fetch(self, url):
            if "bad" in url:
                raise ValueError("Unsupported content type: application/pdf")
            return FakeArticleFetcher().fetch(url)

    repository = FakeRepository()
    publisher = FakePublisher()
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=TwoItemFeedFetcher(),
        article_fetcher=ExplodingArticleFetcher(),
        ai=FakeAI(),
        publisher=publisher,
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    result = agent.run()

    assert result.published_count == 1
    assert result.failure_count == 1
    assert publisher.published == [("Recent Article", "Educational summary for Recent Article.")]
    assert repository.failures == [("Bad Article", "process", "Unsupported content type: application/pdf")]


def test_agent_uses_article_metadata_when_feed_timestamp_is_missing():
    repository = FakeRepository()
    publisher = FakePublisher()
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=FakeMetadataFallbackFeedFetcher(),
        article_fetcher=FakeArticleFetcher(),
        ai=FakeAI(),
        publisher=publisher,
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    result = agent.run()

    assert result.published_count == 1
    assert publisher.published == [("No Feed Date", "Educational summary for No Feed Date.")]


def test_agent_deduplicates_same_story_across_feeds_within_one_run():
    class SyndicatedFeedFetcher:
        def fetch(self, url):
            slug = "copy-a" if "feed-a" in url else "copy-b"
            return f"""
<rss version="2.0">
  <channel>
    <item>
      <title>Same Story</title>
      <link>https://example.com/{slug}</link>
      <pubDate>Thu, 02 Jul 2026 10:30:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

    repository = FakeRepository()
    publisher = FakePublisher()
    agent = ArticleAgent(
        feed_sources=[
            FeedSource(name="Feed A", url="https://example.com/feed-a", category="software-engineering"),
            FeedSource(name="Feed B", url="https://example.com/feed-b", category="software-engineering"),
        ],
        feed_fetcher=SyndicatedFeedFetcher(),
        article_fetcher=FakeArticleFetcher(),
        ai=FakeAI(),
        publisher=publisher,
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    result = agent.run()

    assert result.published_count == 1
    assert len(publisher.published) == 1
    assert any(reason.startswith("duplicate:") for _, reason in repository.rejected)


def test_agent_processes_undated_articles_once_instead_of_dropping_them():
    class UndatedFeedFetcher:
        def fetch(self, url):
            return """
<rss version="2.0">
  <channel>
    <item>
      <title>Undated Article</title>
      <link>https://example.com/undated</link>
    </item>
    <item>
      <title>Recent Article</title>
      <link>https://example.com/recent</link>
      <pubDate>Thu, 02 Jul 2026 10:30:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

    class DatelessArticleFetcher:
        def fetch(self, url):
            marker = "alpha" if "undated" in url else "beta"
            return f"""
<html>
  <head><meta property="og:title" content="Undated Article"></head>
  <body><article><p>Distributed systems retries observability testing architecture pipeline {marker}.</p></article></body>
</html>
"""

    class OrthogonalEmbeddingAI(FakeAI):
        def embed(self, text):
            return [1.0, 0.0] if "alpha" in text else [0.0, 1.0]

    repository = FakeRepository()
    publisher = FakePublisher()
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=UndatedFeedFetcher(),
        article_fetcher=DatelessArticleFetcher(),
        ai=OrthogonalEmbeddingAI(),
        publisher=publisher,
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    # Ties on (score, priority) force the sort to compare the undated
    # article's sentinel date against a tz-aware one.
    result = agent.run()

    assert result.published_count == 2
    assert {title for title, _ in publisher.published} == {"Undated Article", "Recent Article"}
    assert repository.rejected == []


def test_agent_records_prepublish_before_sending_to_telegram():
    order = []

    class OrderTrackingRepository(FakeRepository):
        def record_prepublish(self, article, embedding, text_fingerprint):
            order.append("prepublish")
            super().record_prepublish(article, embedding, text_fingerprint)

        def record_published(self, article, embedding, summary, message_id):
            order.append("published")
            super().record_published(article, embedding, summary, message_id)

    class OrderTrackingPublisher(FakePublisher):
        def publish(self, article, summary):
            order.append("telegram_send")
            return super().publish(article, summary)

    repository = OrderTrackingRepository()
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=FakeFeedFetcher(),
        article_fetcher=FakeArticleFetcher(),
        ai=FakeAI(),
        publisher=OrderTrackingPublisher(),
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    agent.run()

    assert order == ["prepublish", "telegram_send", "published"]
    assert repository.prepublished[0][0] == "Recent Article"


def test_agent_persists_relevance_decision_for_llm_rejections():
    class RejectingAI(FakeAI):
        def judge_relevance(self, article):
            return RelevanceDecision(False, 0.42, "too shallow", ["marketing"], True)

    repository = FakeRepository()
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=FakeFeedFetcher(),
        article_fetcher=FakeArticleFetcher(),
        ai=RejectingAI(),
        publisher=FakePublisher(),
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    agent.run()

    llm_rejects = [record for record in repository.rejected_records if getattr(record, "relevance_score", None) is not None]
    assert len(llm_rejects) == 1
    assert llm_rejects[0].relevance_score == 0.42
    assert llm_rejects[0].relevance_reason == "too shallow"
    assert llm_rejects[0].topics == ("marketing",)
    assert llm_rejects[0].is_marketing_heavy is True


def test_agent_applies_feed_source_entry_limit():
    class TwoItemFeedFetcher:
        def fetch(self, url):
            return """
<rss version="2.0">
  <channel>
    <item>
      <title>First Article</title>
      <link>https://example.com/recent</link>
      <pubDate>Thu, 02 Jul 2026 10:30:00 GMT</pubDate>
    </item>
    <item>
      <title>Second Article</title>
      <link>https://example.com/second</link>
      <pubDate>Thu, 02 Jul 2026 10:30:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

    repository = FakeRepository()
    publisher = FakePublisher()
    source = FeedSource(
        name="Example Engineering",
        url="https://example.com/feed",
        category="software-engineering",
        limit=1,
    )
    agent = ArticleAgent(
        feed_sources=[source],
        feed_fetcher=TwoItemFeedFetcher(),
        article_fetcher=FakeArticleFetcher(),
        ai=FakeAI(),
        publisher=publisher,
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    result = agent.run()

    assert result.fetched_count == 1
    assert [title for title, _ in publisher.published] == ["First Article"]


def test_agent_runs_rule_gate_before_paying_for_embeddings():
    class CountingAI(FakeAI):
        def __init__(self):
            self.embed_calls = 0

        def embed(self, text):
            self.embed_calls += 1
            return super().embed(text)

    class OffTopicArticleFetcher:
        def fetch(self, url):
            return """
<html>
  <body><article><p>Gardening tips for growing tomatoes in your backyard greenhouse this summer season.</p></article></body>
</html>
"""

    ai = CountingAI()
    repository = FakeRepository()
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=FakeFeedFetcher(),
        article_fetcher=OffTopicArticleFetcher(),
        ai=ai,
        publisher=FakePublisher(),
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    result = agent.run()

    assert result.published_count == 0
    assert ai.embed_calls == 0
    assert ("Recent Article", "no_topic_match") in repository.rejected


def test_agent_skips_already_recorded_urls_before_fetching_pages():
    from telbot_agent.dedupe import ExistingArticle
    from telbot_agent.url_utils import normalize_url, stable_hash

    fetched_urls = []

    class RecordingArticleFetcher(FakeArticleFetcher):
        def fetch(self, url):
            fetched_urls.append(url)
            return super().fetch(url)

    repository = FakeRepository()
    repository.existing = [
        ExistingArticle(
            article_id=1,
            normalized_url_hash=stable_hash(normalize_url("https://example.com/recent")),
            canonical_url_hash="other",
            title_hash="other-title",
            embedding=(),
        )
    ]
    agent = ArticleAgent(
        feed_sources=[_source()],
        feed_fetcher=FakeFeedFetcher(),
        article_fetcher=RecordingArticleFetcher(),
        ai=FakeAI(),
        publisher=FakePublisher(),
        repository=repository,
        now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
        max_posts=5,
    )

    result = agent.run()

    assert result.published_count == 0
    assert "https://example.com/recent" not in fetched_urls
    assert repository.rejected == [("Old Article", "not_recent")]


def test_crash_between_send_and_record_does_not_double_post_on_next_run():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from telbot_agent.models import Base
    from telbot_agent.repository import SqlAlchemyArticleRepository

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    class CrashAfterSendPublisher:
        def __init__(self):
            self.sent = []

        def publish(self, article, summary):
            self.sent.append(article.title)
            raise RuntimeError("crashed after Telegram accepted the message")

    def _agent(publisher, session):
        return ArticleAgent(
            feed_sources=[_source()],
            feed_fetcher=FakeFeedFetcher(),
            article_fetcher=FakeArticleFetcher(),
            ai=FakeAI(),
            publisher=publisher,
            repository=SqlAlchemyArticleRepository(session),
            now=lambda: datetime(2026, 7, 2, 12, 0, tzinfo=UTC),
            max_posts=5,
        )

    crashing_publisher = CrashAfterSendPublisher()
    first_session = session_factory()
    _agent(crashing_publisher, first_session).run()
    first_session.close()

    assert crashing_publisher.sent == ["Recent Article"]

    second_publisher = FakePublisher()
    second_session = session_factory()
    result = _agent(second_publisher, second_session).run()
    second_session.close()

    assert second_publisher.published == []
    assert result.published_count == 0
    assert result.skipped_duplicate_count >= 1


class _FakeStreamResponse:
    def __init__(self, status_code, body=b"", content_type="text/html; charset=utf-8"):
        self.status_code = status_code
        self._body = body
        self.headers = {"content-type": content_type}
        self.encoding = "utf-8"

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError("failed", request=None, response=None)

    def iter_bytes(self):
        yield self._body


def _fake_stream(responses, calls):
    from contextlib import contextmanager

    @contextmanager
    def fake_stream(method, url, *, headers, follow_redirects, timeout):
        calls.append((url, headers, follow_redirects, timeout))
        yield responses[min(len(calls), len(responses)) - 1]

    return fake_stream


def test_http_fetcher_retries_transient_status(monkeypatch):
    import httpx

    calls = []
    responses = [
        _FakeStreamResponse(503, b"try again"),
        _FakeStreamResponse(200, b"<html>ok</html>"),
    ]
    monkeypatch.setattr(httpx, "stream", _fake_stream(responses, calls))

    fetcher = HttpFetcher(timeout_seconds=7, max_attempts=2, retry_backoff_seconds=0)

    assert fetcher.fetch("https://example.com/article") == "<html>ok</html>"
    assert len(calls) == 2
    assert calls[0][1]["User-Agent"] == "telegram-channel-agent/0.1"
    assert calls[0][2] is True
    assert calls[0][3] == 7


def test_http_fetcher_rejects_non_text_content_type(monkeypatch):
    import httpx

    responses = [_FakeStreamResponse(200, b"%PDF", content_type="application/pdf")]
    monkeypatch.setattr(httpx, "stream", _fake_stream(responses, []))

    fetcher = HttpFetcher(retry_backoff_seconds=0)

    with pytest.raises(ValueError, match="Unsupported content type"):
        fetcher.fetch("https://example.com/file.pdf")


def test_http_fetcher_rejects_oversized_responses(monkeypatch):
    import httpx

    responses = [_FakeStreamResponse(200, b"x" * 2048)]
    monkeypatch.setattr(httpx, "stream", _fake_stream(responses, []))

    fetcher = HttpFetcher(retry_backoff_seconds=0, max_response_bytes=1024)

    with pytest.raises(ValueError, match="exceeded"):
        fetcher.fetch("https://example.com/huge-feed")


def test_http_fetcher_does_not_retry_http_status_errors(monkeypatch):
    import httpx

    calls = []
    responses = [_FakeStreamResponse(404, b"missing")]
    monkeypatch.setattr(httpx, "stream", _fake_stream(responses, calls))

    fetcher = HttpFetcher(max_attempts=3, retry_backoff_seconds=0)

    with pytest.raises(httpx.HTTPStatusError):
        fetcher.fetch("https://example.com/gone")
    assert len(calls) == 1
