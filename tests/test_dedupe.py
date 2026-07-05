from telbot_agent.dedupe import ExistingArticle, is_near_duplicate, cosine_similarity


def test_cosine_similarity_scores_identical_vectors_as_one():
    assert cosine_similarity([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) == 1.0


def test_cosine_similarity_handles_zero_vector():
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_is_near_duplicate_matches_title_hash_before_embedding():
    existing = [
        ExistingArticle(
            article_id=1,
            normalized_url_hash="url-a",
            canonical_url_hash="canonical-a",
            title_hash="same-title",
            embedding=[0.0, 1.0],
        )
    ]

    result = is_near_duplicate(
        normalized_url_hash="url-b",
        canonical_url_hash="canonical-b",
        title_hash="same-title",
        embedding=[1.0, 0.0],
        existing_articles=existing,
        threshold=0.9,
    )

    assert result.is_duplicate is True
    assert result.reason == "title_hash"
    assert result.article_id == 1


def test_hash_matches_win_over_earlier_embedding_matches():
    existing = [
        ExistingArticle(
            article_id=1,
            normalized_url_hash="url-a",
            canonical_url_hash="canonical-a",
            title_hash="title-a",
            embedding=[1.0, 0.0],  # near-identical embedding, no hash match
        ),
        ExistingArticle(
            article_id=2,
            normalized_url_hash="url-match",
            canonical_url_hash="canonical-b",
            title_hash="title-b",
            embedding=[0.0, 1.0],
        ),
    ]

    result = is_near_duplicate(
        normalized_url_hash="url-match",
        canonical_url_hash="canonical-x",
        title_hash="title-x",
        embedding=[1.0, 0.0],
        existing_articles=existing,
        threshold=0.9,
    )

    assert result.reason == "normalized_url"
    assert result.article_id == 2


def test_is_near_duplicate_tolerates_hash_only_records_without_embeddings():
    existing = [
        ExistingArticle(
            article_id=3,
            normalized_url_hash="url-a",
            canonical_url_hash="canonical-a",
            title_hash="title-a",
            embedding=(),
        )
    ]

    result = is_near_duplicate(
        normalized_url_hash="url-b",
        canonical_url_hash="canonical-b",
        title_hash="title-b",
        embedding=[1.0, 0.0],
        existing_articles=existing,
        threshold=0.9,
    )

    assert result.is_duplicate is False


def test_is_near_duplicate_uses_embedding_similarity():
    existing = [
        ExistingArticle(
            article_id=7,
            normalized_url_hash="url-a",
            canonical_url_hash="canonical-a",
            title_hash="title-a",
            embedding=[0.9, 0.1],
        )
    ]

    result = is_near_duplicate(
        normalized_url_hash="url-b",
        canonical_url_hash="canonical-b",
        title_hash="title-b",
        embedding=[0.89, 0.11],
        existing_articles=existing,
        threshold=0.98,
    )

    assert result.is_duplicate is True
    assert result.reason == "embedding"
    assert result.article_id == 7
