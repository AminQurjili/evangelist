from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
from string import Template

from telbot_agent.config import DEFAULT_AUDIENCE, SummaryPromptConfig, load_summary_prompt
from telbot_agent.relevance import sanitize_untrusted_text


TELEGRAM_MESSAGE_LIMIT = 4096
_MARKDOWN_SPECIALS = re.compile(r"([\\_*`\[])")


@dataclass(frozen=True)
class SummaryInput:
    title: str
    source: str
    url: str
    text: str


def build_summary_prompt(
    article: SummaryInput,
    *,
    audience: str = DEFAULT_AUDIENCE,
    focus: Sequence[str] = (),
    prompt_config: SummaryPromptConfig | None = None,
) -> str:
    config = prompt_config or load_summary_prompt()
    return Template(config.user_template).safe_substitute(
        audience=audience,
        focus=_focus_text(focus),
        title=sanitize_untrusted_text(article.title),
        source=sanitize_untrusted_text(article.source),
        url=article.url,
        text=sanitize_untrusted_text(article.text),
    )


def build_summary_system_prompt(
    prompt_config: SummaryPromptConfig | None = None,
    *,
    audience: str = DEFAULT_AUDIENCE,
) -> str:
    config = prompt_config or load_summary_prompt()
    return Template(config.system_template).safe_substitute(audience=audience)


def escape_markdown(value: str) -> str:
    return _MARKDOWN_SPECIALS.sub(r"\\\1", value)


def format_telegram_message(*, title: str, source: str, url: str, summary: str) -> str:
    head = f"*{escape_markdown(title)}*\n\n"
    if not url or url.startswith("manual://"):
        tail = f"\n\nSource: {escape_markdown(source)}"
    else:
        tail = f"\n\nSource: {escape_markdown(source)}\n[Read article]({url})"
    body = summary.strip()
    budget = TELEGRAM_MESSAGE_LIMIT - len(head) - len(tail)
    if len(body) > budget:
        body = body[: max(budget - 1, 0)].rstrip() + "…"
    return f"{head}{body}{tail}"


def _focus_text(focus: Sequence[str]) -> str:
    return "; ".join(focus)
