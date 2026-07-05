from __future__ import annotations

from dataclasses import dataclass
from math import sqrt
from typing import Sequence


@dataclass(frozen=True)
class ExistingArticle:
    article_id: int
    normalized_url_hash: str
    canonical_url_hash: str
    title_hash: str
    embedding: Sequence[float]


@dataclass(frozen=True)
class DuplicateResult:
    is_duplicate: bool
    reason: str
    article_id: int | None = None
    score: float = 0.0


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = sqrt(sum(value * value for value in left))
    right_norm = sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def is_near_duplicate(
    *,
    normalized_url_hash: str,
    canonical_url_hash: str,
    title_hash: str,
    embedding: Sequence[float],
    existing_articles: Sequence[ExistingArticle],
    threshold: float,
) -> DuplicateResult:
    # Exhaust the cheap hash checks over every article before computing
    # any embedding similarity.
    for article in existing_articles:
        if article.normalized_url_hash == normalized_url_hash:
            return DuplicateResult(True, "normalized_url", article.article_id, 1.0)
        if article.canonical_url_hash and article.canonical_url_hash == canonical_url_hash:
            return DuplicateResult(True, "canonical_url", article.article_id, 1.0)
        if article.title_hash == title_hash:
            return DuplicateResult(True, "title_hash", article.article_id, 1.0)
    best_embedding = DuplicateResult(False, "none")
    for article in existing_articles:
        score = cosine_similarity(embedding, article.embedding)
        if score > best_embedding.score:
            best_embedding = DuplicateResult(score >= threshold, "embedding" if score >= threshold else "none", article.article_id, score)
    return best_embedding if best_embedding.is_duplicate else DuplicateResult(False, "none", score=best_embedding.score)
