"""Which listed items are new, and when a feed is checked next."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.watch.profiles import FeedKind

SUMMARY_THRESHOLD = 3
FETCH_LIMIT = 12
MAX_BACKOFF = timedelta(hours=6)


@dataclass(frozen=True)
class FeedEntry:
    key: str
    kind: FeedKind
    url: str
    caption: str | None
    thumbnail: str | None
    date: datetime | None  # aware UTC


@dataclass(frozen=True)
class Classified:
    new: list[FeedEntry]
    silent: list[FeedEntry]


def as_utc(value: datetime) -> datetime:
    """gallery-dl dates are naive UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def classify(
    entries: list[FeedEntry], known: set[str], *, baseline_done: bool, added_at: datetime
) -> Classified:
    new: list[FeedEntry] = []
    silent: list[FeedEntry] = []
    seen = set(known)
    for entry in entries:
        if entry.key in seen:
            continue
        seen.add(entry.key)
        # Before the first good look everything counts as seen; an unseen item older than the
        # watch itself is a pinned or re-surfaced old post.
        if not baseline_done or (entry.date is not None and entry.date < added_at):
            silent.append(entry)
        else:
            new.append(entry)
    return Classified(new=new, silent=silent)


def next_check_at(now: datetime, interval_minutes: int, failures: int, rand: random.Random) -> datetime:
    interval = timedelta(minutes=interval_minutes)
    if failures <= 0:
        return now + interval * rand.uniform(0.9, 1.1)
    # The exponent is capped first: 2**35 intervals no longer fit in a timedelta.
    return now + min(interval * (2 ** min(failures, 16)), MAX_BACKOFF)
