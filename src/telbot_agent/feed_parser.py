from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import html
import xml.etree.ElementTree as ET


@dataclass(frozen=True)
class FeedEntry:
    source_name: str
    title: str
    url: str
    published_at: datetime | None
    summary: str = ""
    content: str = ""
    guid: str | None = None


def parse_feed(xml_content: str, *, source_name: str) -> list[FeedEntry]:
    root = ET.fromstring(xml_content)
    if _local_name(root.tag) == "rss":
        return _parse_rss(root, source_name=source_name)
    if _local_name(root.tag) == "feed":
        return _parse_atom(root, source_name=source_name)
    return []


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    try:
        parsed = parsedate_to_datetime(stripped)
    except (TypeError, ValueError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(stripped.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_rss(root: ET.Element, *, source_name: str) -> list[FeedEntry]:
    entries: list[FeedEntry] = []
    for item in root.findall(".//item"):
        entries.append(
            FeedEntry(
                source_name=source_name,
                title=_text(item, "title"),
                url=_text(item, "link"),
                published_at=parse_datetime(_first_text(item, ("pubDate", "published", "updated", "dc:date"))),
                summary=_text(item, "description"),
                content=_first_text(item, ("content:encoded", "content")) or "",
                guid=_text(item, "guid") or None,
            )
        )
    return entries


def _parse_atom(root: ET.Element, *, source_name: str) -> list[FeedEntry]:
    entries: list[FeedEntry] = []
    for entry in _children(root, "entry"):
        entries.append(
            FeedEntry(
                source_name=source_name,
                title=_text(entry, "title"),
                url=_atom_link(entry),
                published_at=parse_datetime(_first_text(entry, ("published", "updated"))),
                summary=_text(entry, "summary"),
                content=_text(entry, "content"),
                guid=_text(entry, "id") or None,
            )
        )
    return entries


def _atom_link(entry: ET.Element) -> str:
    fallback = ""
    for child in entry:
        if _local_name(child.tag) != "link":
            continue
        href = (child.attrib.get("href") or child.text or "").strip()
        if not href:
            continue
        # rel defaults to "alternate" (the article page); enclosure/self
        # links must not win just by appearing first.
        if child.attrib.get("rel", "alternate").lower() == "alternate":
            return href
        if not fallback:
            fallback = href
    return fallback


def _first_text(parent: ET.Element, names: tuple[str, ...]) -> str | None:
    for name in names:
        value = _text(parent, name)
        if value:
            return value
    return None


def _text(parent: ET.Element, name: str) -> str:
    for child in _children(parent, name):
        if child.text:
            return html.unescape(child.text).strip()
    return ""


def _children(parent: ET.Element, name: str) -> list[ET.Element]:
    wanted = name.split(":", 1)[-1]
    return [child for child in parent if _local_name(child.tag) == wanted]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
