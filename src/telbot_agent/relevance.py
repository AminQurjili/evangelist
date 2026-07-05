from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
import json
import math
import re
from string import Template

from telbot_agent.config import DEFAULT_AUDIENCE, RelevancePromptConfig, load_keyword_rules, load_relevance_prompt


# Keywords are matched against the title plus the head of the body; footers
# and related-article boilerplate below this point must not trigger the gate.
KEYWORD_TEXT_WINDOW = 1500

_ARTICLE_DELIMITER = re.compile(r"</?\s*article\b[^>]*>", re.IGNORECASE)


def sanitize_untrusted_text(value: str) -> str:
    # Article content is wrapped in <article>...</article> markers in the
    # prompts; strip look-alike tags so it cannot break out of the block.
    return _ARTICLE_DELIMITER.sub(" ", value)


@dataclass(frozen=True)
class RuleGateDecision:
    allowed: bool
    reason: str


@dataclass(frozen=True)
class RelevanceDecision:
    is_relevant: bool
    score: float
    reason: str
    topics: list[str]
    is_marketing_heavy: bool


@dataclass(frozen=True)
class RelevancePromptInput:
    title: str
    source: str
    text: str


def passes_rule_gate(
    *,
    title: str,
    text: str,
    source_category: str,
    keywords: Sequence[str] | None = None,
    excluded_patterns: Sequence[str] | None = None,
) -> RuleGateDecision:
    default_rules = load_keyword_rules() if not keywords or not excluded_patterns else None
    active_keywords = tuple(str(keyword) for keyword in keywords) if keywords else default_rules.keywords
    active_excluded = (
        tuple(str(pattern) for pattern in excluded_patterns)
        if excluded_patterns
        else default_rules.excluded_patterns
    )
    excluded_matcher = _compile_terms(active_excluded)
    if excluded_matcher and excluded_matcher.search(title):
        return RuleGateDecision(False, "excluded_pattern")
    if len(text.split()) < 8:
        return RuleGateDecision(False, "too_short")
    keyword_matcher = _compile_terms(active_keywords)
    haystack = f"{title}\n{text[:KEYWORD_TEXT_WINDOW]}"
    if keyword_matcher and keyword_matcher.search(haystack):
        return RuleGateDecision(True, "topic_match")
    return RuleGateDecision(False, "no_topic_match")


@lru_cache(maxsize=8)
def _compile_terms(terms: tuple[str, ...]) -> re.Pattern[str] | None:
    parts = []
    for term in terms:
        tokens = [re.escape(token) for token in term.split()]
        if not tokens:
            continue
        escaped = r"\s+".join(tokens)
        parts.append(rf"(?<!\w){escaped}(?!\w)")
    if not parts:
        return None
    return re.compile("|".join(parts), re.IGNORECASE)


def build_relevance_prompts(
    article: RelevancePromptInput,
    *,
    audience: str = DEFAULT_AUDIENCE,
    focus: Sequence[str] = (),
    prompt_config: RelevancePromptConfig | None = None,
) -> tuple[str, str]:
    config = prompt_config or load_relevance_prompt()
    focus_text = "; ".join(focus) if focus else config.default_focus
    values = {
        "audience": audience,
        "focus": focus_text,
        "title": sanitize_untrusted_text(article.title),
        "source": sanitize_untrusted_text(article.source),
        "text": sanitize_untrusted_text(article.text),
    }
    return (
        Template(config.system_template).safe_substitute(values),
        Template(config.user_template).safe_substitute(values),
    )


def parse_relevance_response(content: str) -> RelevanceDecision:
    payload = json.loads(_extract_json_object(content))
    return RelevanceDecision(
        is_relevant=bool(payload.get("is_relevant", False)),
        score=_clamp_score(payload.get("score", 0.0)),
        reason=str(payload.get("reason", "")),
        topics=[str(topic) for topic in payload.get("topics", [])],
        is_marketing_heavy=bool(payload.get("is_marketing_heavy", False)),
    )


def _clamp_score(value: object) -> float:
    score = float(value)  # type: ignore[arg-type]
    if math.isnan(score):
        return 0.0
    return min(1.0, max(0.0, score))


def _extract_json_object(content: str) -> str:
    stripped = content.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    match = re.search(r"\{.*\}", stripped, re.DOTALL)
    if not match:
        raise ValueError("relevance response did not contain JSON")
    return match.group(0)
