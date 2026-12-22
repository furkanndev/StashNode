"""New-item decisions and check scheduling for profile watch."""

import random
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from app.watch.detect import FeedEntry, as_utc, classify, newest_posts, next_check_at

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


def _posts(count: int, *, start: int = 1) -> list[FeedEntry]:
    """posts:<n>, each a minute newer than the one before, newest first."""
    return [_entry(f"posts:{n}", NOW + timedelta(minutes=n)) for n in range(start + count - 1, start - 1, -1)]


def _keys(entries: list[FeedEntry]) -> set[str]:
    return {e.key for e in entries}


def test_only_five_newest_posts_are_new() -> None:
    result = classify(_posts(8), set(), baseline_done=True, added_at=ADDED)
    assert _keys(result.new) == {f"posts:{n}" for n in (8, 7, 6, 5, 4)}
    assert _keys(result.silent) == {"posts:3", "posts:2", "posts:1"}


def test_pinned_old_posts_do_not_take_a_place() -> None:
    pinned = [_entry(f"posts:old{n}", datetime(2025, 1, n, tzinfo=timezone.utc)) for n in (1, 2, 3)]
    result = classify(pinned + _posts(5), set(), baseline_done=True, added_at=ADDED)
    assert _keys(result.new) == _keys(_posts(5)) and _keys(result.silent) == _keys(pinned)


def test_undated_posts_come_last() -> None:
    undated = [_entry("posts:a"), _entry("posts:b")]
    assert newest_posts(undated + _posts(4)) == _keys(_posts(4)) | {"posts:a"}


def test_all_stories_count() -> None:
    stories = [replace(e, key=f"stories:{n}", kind="stories") for n, e in enumerate(_posts(8))]
    assert len(classify(stories, set(), baseline_done=True, added_at=ADDED).new) == 8


def test_sixth_post_is_not_news_after_a_deletion() -> None:
    posts = _posts(6)
    first = classify(posts, set(), baseline_done=True, added_at=ADDED)
    known = _keys(first.new) | _keys(first.silent)
    assert classify(posts[1:], known, baseline_done=True, added_at=ADDED).new == []
