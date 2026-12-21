"""New-item decisions and check scheduling for profile watch."""

import random
from datetime import datetime, timedelta, timezone

from app.watch.detect import FeedEntry, as_utc, classify, next_check_at

NOW = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
ADDED = datetime(2026, 12, 22, 9, tzinfo=timezone.utc)


def _entry(key: str, date: datetime | None = None) -> FeedEntry:
    return FeedEntry(key=key, kind="posts", url=f"https://e/{key}", caption=None, thumbnail=None, date=date)


def test_no_baseline_everything_silent() -> None:
    entries = [_entry("posts:1", NOW), _entry("posts:2")]
    result = classify(entries, set(), baseline_done=False, added_at=ADDED)
    assert result.new == [] and result.silent == entries


def test_known_keys_ignored_and_new_detected() -> None:
    a, b = _entry("posts:1", NOW), _entry("posts:2", NOW)
    result = classify([a, b], {"posts:1"}, baseline_done=True, added_at=ADDED)
    assert result.new == [b] and result.silent == []


def test_pinned_old_post_is_silent() -> None:
    old = _entry("posts:9", datetime(2025, 1, 1, tzinfo=timezone.utc))
    result = classify([old], set(), baseline_done=True, added_at=ADDED)
    assert result.silent == [old] and result.new == []


def test_naive_date_compared_as_utc() -> None:
    e = _entry("posts:1", as_utc(datetime(2026, 12, 22, 11)))
    assert e.date.tzinfo is timezone.utc
    assert classify([e], set(), baseline_done=True, added_at=ADDED).new == [e]


def test_as_utc_converts_aware_dates() -> None:
    plus3 = timezone(timedelta(hours=3))
    assert as_utc(datetime(2026, 12, 22, 13, tzinfo=plus3)) == datetime(2026, 12, 22, 10, tzinfo=timezone.utc)


def test_entry_without_date_is_new_after_baseline() -> None:
    e = _entry("posts:1")
    assert classify([e], set(), baseline_done=True, added_at=ADDED).new == [e]


def test_duplicate_keys_counted_once() -> None:
    a = _entry("posts:1", NOW)
    result = classify([a, _entry("posts:1", NOW)], set(), baseline_done=True, added_at=ADDED)
    assert result.new == [a]


def test_next_check_jitter_bounds() -> None:
    deltas = set()
    for seed in range(50):
        delta = next_check_at(NOW, 45, 0, random.Random(seed)) - NOW
        assert timedelta(minutes=40.5) <= delta <= timedelta(minutes=49.5)
        deltas.add(delta)
    assert len(deltas) > 1


def test_backoff_doubles_and_caps_at_6h() -> None:
    assert next_check_at(NOW, 45, 1, random.Random(0)) - NOW == timedelta(minutes=90)
    assert next_check_at(NOW, 45, 2, random.Random(0)) - NOW == timedelta(minutes=180)
    assert next_check_at(NOW, 45, 5, random.Random(0)) - NOW == timedelta(hours=6)


def test_backoff_does_not_overflow_after_many_failures() -> None:
    for failures in (35, 40, 1000):
        assert next_check_at(NOW, 45, failures, random.Random(0)) - NOW == timedelta(hours=6)
