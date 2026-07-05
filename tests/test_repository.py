from dataclasses import replace
from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from telbot_agent.agent import StoredArticleRecord
from telbot_agent.models import Article, Base, Summary, TelegramPost
from telbot_agent.repository import SqlAlchemyArticleRepository


def _repository():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    return SqlAlchemyArticleRepository(session), session


def _record():
    return StoredArticleRecord(
        title="Reliable Pipelines",
        source="Example Engineering",
        url="https://example.com/pipelines",
        canonical_url="https://example.com/pipelines",
        published_at=datetime(2026, 7, 2, 10, 0, tzinfo=UTC),
        source_priority=5,
        category="data-engineering",
        normalized_url_hash="url-hash",
        canonical_url_hash="canonical-hash",
        title_hash="title-hash",
        relevance_score=0.9,
        relevance_reason="technical",
    )


def test_record_prepublish_commits_immediately_and_survives_rollback():
    repository, session = _repository()

    repository.record_prepublish(_record(), [0.1, 0.2], text_fingerprint="fp-hash")
    session.rollback()

    article = session.query(Article).one()
    assert article.status == "publishing"
    assert article.relevance_score == 0.9
    existing = repository.existing_articles()
    assert len(existing) == 1
    assert existing[0].normalized_url_hash == "url-hash"
    assert existing[0].embedding == [0.1, 0.2]


def test_record_published_upgrades_prepublished_row_and_commits():
    repository, session = _repository()

    repository.record_prepublish(_record(), [0.1, 0.2], text_fingerprint="fp-hash")
    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)
    session.rollback()

    article = session.query(Article).one()
    assert article.status == "published"
    assert session.query(Summary).one().summary_text == "Summary text"
    assert session.query(TelegramPost).one().message_id == 42


def test_failed_write_rolls_back_and_session_stays_usable():
    repository, session = _repository()
    repository.record_prepublish(_record(), [0.1, 0.2], text_fingerprint="fp-hash")

    conflicting = replace(
        _record(),
        url="https://example.com/other",
        normalized_url_hash="other-url-hash",
        # same canonical hash as the first record -> unique constraint violation
    )
    try:
        repository.record_prepublish(conflicting, [0.3, 0.4], text_fingerprint="fp-2")
    except Exception:
        pass
    else:  # pragma: no cover - the write must fail
        raise AssertionError("expected the conflicting write to fail")

    repository.record_rejected(
        replace(
            _record(),
            url="https://example.com/clean",
            canonical_url="https://example.com/clean",
            normalized_url_hash="clean-url-hash",
            canonical_url_hash="clean-canonical-hash",
            title_hash="clean-title-hash",
        ),
        "no_topic_match",
    )
    session.rollback()

    statuses = {article.status for article in session.query(Article).all()}
    assert statuses == {"publishing", "rejected"}


def test_record_published_stores_summary_embedding_and_telegram_post_without_article_text():
    repository, session = _repository()

    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)
    session.commit()

    article = session.query(Article).one()
    assert article.title == "Reliable Pipelines"
    assert not hasattr(article, "text")
    assert session.query(Summary).one().summary_text == "Summary text"
    assert session.query(TelegramPost).one().message_id == 42


def test_existing_articles_returns_embedding_dedupe_records():
    repository, session = _repository()
    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)
    session.commit()

    existing = repository.existing_articles()

    assert len(existing) == 1
    assert existing[0].normalized_url_hash == "url-hash"
    assert existing[0].embedding == [0.1, 0.2]


def test_existing_articles_includes_hashes_of_articles_without_embeddings():
    repository, session = _repository()
    repository.record_rejected(_record(), "llm:not_relevant")

    existing = repository.existing_articles()

    assert len(existing) == 1
    assert existing[0].normalized_url_hash == "url-hash"
    assert list(existing[0].embedding) == []


def test_existing_articles_omits_embeddings_older_than_dedupe_window():
    repository, session = _repository()
    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)
    article = session.query(Article).one()
    article.created_at = datetime(2020, 1, 1, tzinfo=UTC)
    session.commit()

    existing = repository.existing_articles()

    assert len(existing) == 1
    assert existing[0].normalized_url_hash == "url-hash"
    assert list(existing[0].embedding) == []


def test_database_metrics_counts_persisted_article_summary_and_post_rows():
    repository, session = _repository()
    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)
    repository.record_rejected(
        replace(
            _record(),
            title="Old Pipeline",
            url="https://example.com/old",
            canonical_url="https://example.com/old",
            normalized_url_hash="old-url-hash",
            canonical_url_hash="old-canonical-hash",
            title_hash="old-title-hash",
        ),
        "not_recent",
    )
    session.commit()

    metrics = repository.database_metrics()

    assert metrics.articles_total == 2
    assert metrics.articles_published == 1
    assert metrics.articles_rejected == 1
    assert metrics.articles_publish_failed == 0
    assert metrics.summaries_total == 1
    assert metrics.telegram_posts_total == 1
    assert metrics.articles_by_status == {"published": 1, "rejected": 1}
    assert metrics.latest_article_created_at is not None


def test_record_published_stores_configured_prompt_version():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    repository = SqlAlchemyArticleRepository(session, prompt_version="summary-yaml-v1")

    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)
    session.commit()

    assert session.query(Summary).one().prompt_version == "summary-yaml-v1"


def test_record_rejected_stores_rejected_status():
    repository, session = _repository()

    repository.record_rejected(_record(), "not_recent")
    session.commit()

    article = session.query(Article).one()
    assert article.status == "rejected"
    assert article.last_error == "not_recent"


def test_record_rejected_persists_relevance_decision_data():
    repository, session = _repository()
    record = replace(
        _record(),
        relevance_score=0.35,
        relevance_reason="marketing heavy",
        topics=("vendor", "event"),
        is_marketing_heavy=True,
    )

    repository.record_rejected(record, "llm:marketing heavy")

    article = session.query(Article).one()
    assert article.relevance_score == 0.35
    assert article.relevance_reason == "marketing heavy"
    assert article.extraction_diagnostics == {"topics": ["vendor", "event"], "is_marketing_heavy": True}


def test_record_rejected_does_not_downgrade_published_articles():
    repository, session = _repository()
    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)

    repository.record_rejected(_record(), "not_recent")

    article = session.query(Article).one()
    assert article.status == "published"
    assert article.last_error is None


def test_record_failure_does_not_downgrade_published_articles():
    repository, session = _repository()
    repository.record_published(_record(), [0.1, 0.2], "Summary text", 42)

    repository.record_failure(_record(), "publish", "Telegram 500")

    article = session.query(Article).one()
    assert article.status == "published"
    assert session.query(TelegramPost).count() == 1


def test_record_publish_failure_marks_article_and_telegram_post_failed():
    repository, session = _repository()

    repository.record_failure(_record(), "publish", "Telegram 500")
    session.commit()

    article = session.query(Article).one()
    post = session.query(TelegramPost).one()
    assert article.status == "publish_failed"
    assert article.retry_count == 1
    assert article.last_error == "publish: Telegram 500"
    assert post.publish_status == "publish_failed"
    assert post.failure_reason == "Telegram 500"
    assert post.retry_count == 1
