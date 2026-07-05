from telbot_agent.models import ARTICLE_STATUSES, Base


def test_article_statuses_match_design():
    assert ARTICLE_STATUSES == {
        "discovered",
        "extracted",
        "duplicate",
        "rejected",
        "summarized",
        "publishing",
        "published",
        "publish_failed",
    }


def test_model_metadata_contains_design_tables():
    assert set(Base.metadata.tables) == {
        "feed_sources",
        "articles",
        "article_embeddings",
        "summaries",
        "telegram_posts",
    }


def test_summary_model_column_is_provider_neutral():
    columns = set(Base.metadata.tables["summaries"].columns.keys())

    assert "llm_provider_model" in columns
    assert "openrouter_model" not in columns
