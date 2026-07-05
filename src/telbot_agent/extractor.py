from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
import json
import re

from telbot_agent.feed_parser import parse_datetime


@dataclass(frozen=True)
class ExtractedMetadata:
    title: str = ""
    canonical_url: str = ""
    published_at: datetime | None = None
    text: str = ""


def extract_metadata_from_html(html_content: str) -> ExtractedMetadata:
    parser = _MetadataParser()
    parser.feed(html_content)
    json_ld = _extract_json_ld_metadata(parser.json_ld_blocks)
    return ExtractedMetadata(
        title=parser.title or json_ld.get("title", ""),
        canonical_url=parser.canonical_url,
        published_at=parser.published_at or parse_datetime(json_ld.get("published_at")),
        text=_normalize_text(" ".join(parser.text_parts)),
    )


def fallback_text(*, entry_title: str, entry_summary: str = "", entry_content: str = "") -> str:
    parts: list[str] = []
    seen: set[str] = set()
    for value in (entry_title, entry_summary, entry_content):
        normalized = _normalize_text(_strip_tags(value))
        if normalized and normalized not in seen:
            parts.append(normalized)
            seen.add(normalized)
    return "\n\n".join(parts)


# Lower value = more trustworthy source for the publication date.
_DATE_META_PRIORITY = {
    "article:published_time": 0,
    "datePublished": 1,
    "pubdate": 2,
    "date": 3,
}
_CAPTURE_TAGS = {"article", "main", "p", "h1", "h2", "h3", "li", "pre", "blockquote"}
_SKIP_TAGS = {"script", "style", "nav", "footer", "header", "aside"}


class _MetadataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.canonical_url = ""
        self.published_at: datetime | None = None
        self.text_parts: list[str] = []
        self.json_ld_blocks: list[str] = []
        self._published_priority: int | None = None
        self._in_json_ld = False
        # Depth counters instead of booleans: </p> inside <article> must not
        # stop capture, and </script> inside <nav> must not re-enable it.
        self._capture_depth = 0
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {key.lower(): value or "" for key, value in attrs}
        lowered = tag.lower()
        if lowered == "meta":
            name = attrs_dict.get("property") or attrs_dict.get("name") or attrs_dict.get("itemprop")
            content = attrs_dict.get("content", "")
            if name in {"og:title", "twitter:title"} and content and not self.title:
                self.title = content.strip()
            self._record_published(name, content)
        elif lowered == "link":
            rel_tokens = attrs_dict.get("rel", "").lower().split()
            href = attrs_dict.get("href", "").strip()
            if "canonical" in rel_tokens and href and not self.canonical_url:
                self.canonical_url = href
        elif lowered in _SKIP_TAGS:
            self._skip_depth += 1
            if lowered == "script" and attrs_dict.get("type") == "application/ld+json":
                self._in_json_ld = True
                self.json_ld_blocks.append("")
        elif lowered in _CAPTURE_TAGS:
            self._capture_depth += 1

    def handle_endtag(self, tag: str) -> None:
        lowered = tag.lower()
        if lowered in _SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            if lowered == "script":
                self._in_json_ld = False
        elif lowered in _CAPTURE_TAGS:
            self._capture_depth = max(0, self._capture_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self.json_ld_blocks[-1] += data
        elif self._capture_depth > 0 and self._skip_depth == 0:
            text = data.strip()
            if text:
                self.text_parts.append(text)

    def _record_published(self, name: str | None, content: str) -> None:
        if name is None or not content:
            return
        priority = _DATE_META_PRIORITY.get(name)
        if priority is None:
            return
        if self._published_priority is not None and priority >= self._published_priority:
            return
        parsed = parse_datetime(content)
        if parsed is not None:
            self.published_at = parsed
            self._published_priority = priority


_PREFERRED_JSON_LD_TYPES = {"Article", "BlogPosting", "NewsArticle", "TechArticle"}


def _extract_json_ld_metadata(blocks: list[str]) -> dict[str, str]:
    fallback: dict[str, str] | None = None
    for block in blocks:
        try:
            loaded = json.loads(block)
        except json.JSONDecodeError:
            continue
        items = loaded if isinstance(loaded, list) else [loaded]
        for item in items:
            if not isinstance(item, dict):
                continue
            nodes = [item]
            graph = item.get("@graph")
            if isinstance(graph, list):
                nodes.extend(node for node in graph if isinstance(node, dict))
            for node in nodes:
                metadata = {
                    "title": str(node.get("headline") or node.get("name") or ""),
                    "published_at": str(node.get("datePublished") or node.get("dateCreated") or ""),
                }
                if not metadata["title"] and not metadata["published_at"]:
                    continue
                if _is_article_node(node):
                    return metadata
                if fallback is None:
                    fallback = metadata
    return fallback or {}


def _is_article_node(node: dict) -> bool:
    node_type = node.get("@type", "")
    types = node_type if isinstance(node_type, list) else [node_type]
    return any(str(value) in _PREFERRED_JSON_LD_TYPES for value in types)


def _strip_tags(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value)


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()
