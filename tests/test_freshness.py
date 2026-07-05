from datetime import UTC, datetime, timedelta

from telbot_agent.freshness import is_recent


def test_missing_timestamp_is_not_recent():
    now = datetime(2026, 7, 2, 12, 0, tzinfo=UTC)
    assert is_recent(None, now=now, window=timedelta(hours=3)) is False


def test_timestamp_inside_window_is_recent():
    now = datetime(2026, 7, 2, 12, 0, tzinfo=UTC)
    published_at = datetime(2026, 7, 2, 9, 1, tzinfo=UTC)

    assert is_recent(published_at, now=now, window=timedelta(hours=3)) is True


def test_timestamp_outside_window_is_not_recent():
    now = datetime(2026, 7, 2, 12, 0, tzinfo=UTC)
    published_at = datetime(2026, 7, 2, 8, 59, tzinfo=UTC)

    assert is_recent(published_at, now=now, window=timedelta(hours=3)) is False


def test_slightly_future_timestamp_tolerates_clock_skew():
    now = datetime(2026, 7, 2, 12, 0, tzinfo=UTC)
    published_at = datetime(2026, 7, 2, 12, 10, tzinfo=UTC)

    assert is_recent(published_at, now=now, window=timedelta(hours=3)) is True


def test_far_future_timestamp_is_not_recent():
    now = datetime(2026, 7, 2, 12, 0, tzinfo=UTC)
    published_at = datetime(2026, 7, 2, 13, 0, tzinfo=UTC)

    assert is_recent(published_at, now=now, window=timedelta(hours=3)) is False
