"""Which listed items are new, and when a feed is checked next."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.watch.profiles import FeedKind

SUMMARY_THRESHOLD = 3
FETCH_LIMIT = 12
RECENT_POSTS = 5
MAX_BACKOFF = timedelta(hours=6)


class FeedFetchError(Exception):
    """A feed could not be listed. `auth` is True when the platform wants a session or blocked us."""

    def __init__(self, message: str, *, auth: bool) -> None:
        super().__init__(message)
        self.auth = auth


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


def newest_posts(entries: list[FeedEntry]) -> set[str]:
    """Keys of the newest few posts by date; pinned old ones come first in a listing. Undated ones go last."""
    dated = sorted((e for e in entries if e.date is not None), key=lambda e: e.date, reverse=True)
    undated = [e for e in entries if e.date is None]
    return {e.key for e in (dated + undated)[:RECENT_POSTS]}


def classify(
    entries: list[FeedEntry], known: set[str], *, baseline_done: bool, added_at: datetime
) -> Classified:
    new: list[FeedEntry] = []
    silent: list[FeedEntry] = []
    seen = set(known)
    recent = newest_posts([e for e in entries if e.kind == "posts"])
    for entry in entries:
        if entry.key in seen:
            continue
        seen.add(entry.key)
        # Before the first good look everything counts as seen; an unseen item older than the
        # watch itself is a pinned or re-surfaced old post. Posts past the newest few are never
        # announced, not even when a deletion later moves them up.
        old = entry.date is not None and entry.date < added_at
        if not baseline_done or old or (entry.kind == "posts" and entry.key not in recent):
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
