from __future__ import annotations

from datetime import UTC, datetime, timedelta

# Publishers with a slightly-ahead clock must not have every fresh article
# rejected as "from the future".
FUTURE_SKEW_TOLERANCE = timedelta(minutes=15)


def is_recent(published_at: datetime | None, *, now: datetime | None = None, window: timedelta) -> bool:
    if published_at is None:
        return False
    reference = now or datetime.now(UTC)
    published = published_at
    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    published = published.astimezone(UTC)
    reference = reference.astimezone(UTC) if reference.tzinfo else reference.replace(tzinfo=UTC)
    age = reference - published
    return -FUTURE_SKEW_TOLERANCE <= age <= window
