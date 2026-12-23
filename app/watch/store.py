"""SQLite storage for watched profiles, their feeds and the items seen on them."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Collection, Literal

from app.watch.profiles import FeedKind, Platform, ProfileRef, feeds_for

ItemState = Literal["silent", "pending", "notified", "dropped", "logged"]

STORY_KEEP_DAYS = 7
POSTS_KEEP = 200


class DuplicateProfileError(Exception):
    """The profile is already on the watch list."""


@dataclass(frozen=True)
class Profile:
    id: int
    platform: Platform
    username: str
    added_at: str
    paused: bool


@dataclass(frozen=True)
class Feed:
    id: int
    profile_id: int
    platform: Platform
    username: str
    kind: FeedKind
    baseline_done: bool
    last_checked_at: str | None
    last_success_at: str | None
    next_check_at: str
    failures: int
    last_error: str | None
    last_error_auth: bool
    needs_login: bool
    error_notified: bool
    profile_added_at: str


@dataclass(frozen=True)
class Item:
    id: int
    profile_id: int
    key: str
    kind: FeedKind
    url: str
    caption: str | None
    thumbnail: str | None
    item_date: str | None
    first_seen_at: str
    state: ItemState
    notified_at: str | None


@dataclass(frozen=True)
class NewItem:
    key: str
    kind: FeedKind
    url: str
    caption: str | None
    thumbnail: str | None
    item_date: str | None


_FEED_SELECT = """
    SELECT f.*, p.platform, p.username, p.added_at AS profile_added_at
    FROM watch_feeds f JOIN watched_profiles p ON p.id = f.profile_id
"""


def _marks(values: Collection[object]) -> str:
    return ",".join("?" * len(values))


def _profile(row: sqlite3.Row) -> Profile:
    return Profile(int(row["id"]), row["platform"], row["username"], row["added_at"], bool(row["paused"]))


def _feed(row: sqlite3.Row) -> Feed:
    return Feed(
        id=int(row["id"]),
        profile_id=int(row["profile_id"]),
        platform=row["platform"],
        username=row["username"],
        kind=row["kind"],
        baseline_done=bool(row["baseline_done"]),
        last_checked_at=row["last_checked_at"],
        last_success_at=row["last_success_at"],
        next_check_at=row["next_check_at"],
        failures=int(row["failures"]),
        last_error=row["last_error"],
        last_error_auth=bool(row["last_error_auth"]),
        needs_login=bool(row["needs_login"]),
        error_notified=bool(row["error_notified"]),
        profile_added_at=row["profile_added_at"],
    )


def _item(row: sqlite3.Row) -> Item:
    return Item(
        id=int(row["id"]),
        profile_id=int(row["profile_id"]),
        key=row["item_key"],
        kind=row["kind"],
        url=row["url"],
        caption=row["caption"],
        thumbnail=row["thumbnail"],
        item_date=row["item_date"],
        first_seen_at=row["first_seen_at"],
        state=row["state"],
        notified_at=row["notified_at"],
    )


class WatchStore:
    """Thread-safe repository; shares the database file with the download jobs."""

    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=30.0)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS watched_profiles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    platform TEXT NOT NULL,
                    username TEXT NOT NULL,
                    added_at TEXT NOT NULL,
                    paused INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (platform, username)
                );
                CREATE TABLE IF NOT EXISTS watch_feeds (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    profile_id INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    baseline_done INTEGER NOT NULL DEFAULT 0,
                    last_checked_at TEXT,
                    last_success_at TEXT,
                    next_check_at TEXT NOT NULL,
                    failures INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    last_error_auth INTEGER NOT NULL DEFAULT 0,
                    needs_login INTEGER NOT NULL DEFAULT 0,
                    error_notified INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (profile_id, kind)
                );
                CREATE TABLE IF NOT EXISTS watch_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    profile_id INTEGER NOT NULL,
                    item_key TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    url TEXT NOT NULL,
                    caption TEXT,
                    thumbnail TEXT,
                    item_date TEXT,
                    first_seen_at TEXT NOT NULL,
                    state TEXT NOT NULL,
                    notified_at TEXT,
                    UNIQUE (profile_id, item_key)
                );
                CREATE INDEX IF NOT EXISTS idx_watch_items_state ON watch_items(state);
                """
            )
            # Accounts added before a kind of feed existed get it too.
            for row in self._conn.execute("SELECT id, platform, added_at FROM watched_profiles").fetchall():
                self._conn.executemany(
                    "INSERT OR IGNORE INTO watch_feeds (profile_id, kind, next_check_at) VALUES (?, ?, ?)",
                    [(row["id"], kind, row["added_at"]) for kind in feeds_for(row["platform"])],
                )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # Profiles

    def add_profile(self, ref: ProfileRef, now: str) -> Profile:
        with self._lock:
            try:
                cursor = self._conn.execute(
                    "INSERT INTO watched_profiles (platform, username, added_at) VALUES (?, ?, ?)",
                    (ref.platform, ref.username, now),
                )
            except sqlite3.IntegrityError as exc:
                self._conn.rollback()  # the failed insert opened a transaction, which locks out every other writer
                raise DuplicateProfileError(f"{ref.platform}/{ref.username}") from exc
            profile_id = int(cursor.lastrowid)
            self._conn.executemany(
                "INSERT INTO watch_feeds (profile_id, kind, next_check_at) VALUES (?, ?, ?)",
                [(profile_id, kind, now) for kind in feeds_for(ref.platform)],
            )
            self._conn.commit()
            profile = self.get_profile(profile_id)
            assert profile is not None
            return profile

    def get_profile(self, profile_id: int) -> Profile | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM watched_profiles WHERE id = ?", (profile_id,)).fetchone()
            return _profile(row) if row else None

    def list_profiles(self) -> list[Profile]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM watched_profiles ORDER BY id").fetchall()
            return [_profile(row) for row in rows]

    def delete_profile(self, profile_id: int) -> bool:
        with self._lock:
            cursor = self._conn.execute("DELETE FROM watched_profiles WHERE id = ?", (profile_id,))
            self._conn.execute("DELETE FROM watch_feeds WHERE profile_id = ?", (profile_id,))
            self._conn.execute("DELETE FROM watch_items WHERE profile_id = ?", (profile_id,))
            self._conn.commit()
            return cursor.rowcount > 0

    def set_paused(self, profile_id: int, paused: bool) -> Profile | None:
        with self._lock:
            self._conn.execute("UPDATE watched_profiles SET paused = ? WHERE id = ?", (int(paused), profile_id))
            self._conn.commit()
            return self.get_profile(profile_id)

    # Feeds

    def feeds_of(self, profile_id: int) -> list[Feed]:
        with self._lock:
            rows = self._conn.execute(_FEED_SELECT + " WHERE f.profile_id = ? ORDER BY f.id", (profile_id,))
            return [_feed(row) for row in rows.fetchall()]

    def get_feed(self, feed_id: int) -> Feed | None:
        with self._lock:
            row = self._conn.execute(_FEED_SELECT + " WHERE f.id = ?", (feed_id,)).fetchone()
            return _feed(row) if row else None

    def due_feeds(self, now: str, off: frozenset[str] = frozenset()) -> list[Feed]:
        """Feeds whose time has come, except on the platforms switched off."""
        with self._lock:
            rows = self._conn.execute(
                _FEED_SELECT + f" WHERE p.paused = 0 AND p.platform NOT IN ({_marks(off)}) AND f.next_check_at <= ? "
                "ORDER BY f.next_check_at, f.id",
                (*off, now),
            )
            return [_feed(row) for row in rows.fetchall()]

    def next_due_at(self, off: frozenset[str] = frozenset()) -> str | None:
        """Earliest next check among the feeds due_feeds() can return."""
        with self._lock:
            row = self._conn.execute(
                "SELECT MIN(f.next_check_at) FROM watch_feeds f "
                f"JOIN watched_profiles p ON p.id = f.profile_id WHERE p.paused = 0 AND p.platform NOT IN ({_marks(off)})",
                (*off,),
            ).fetchone()
            return row[0] if row else None

    def delay_feeds_until(self, at: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE watch_feeds SET next_check_at = ? WHERE next_check_at < ?", (at, at))
            self._conn.commit()

    def cap_next_checks(self, platform: Platform, at: str) -> None:
        """No healthy feed of the platform waits longer than this; failing feeds keep their backoff, photos their own pace."""
        with self._lock:
            self._conn.execute(
                "UPDATE watch_feeds SET next_check_at = ? WHERE failures = 0 AND kind != 'avatar' AND next_check_at > ? "
                "AND profile_id IN (SELECT id FROM watched_profiles WHERE platform = ?)",
                (at, at, platform),
            )
            self._conn.commit()

    def recheck_login(self, platform: Platform, at: str, *, refused: bool = True) -> None:
        """Check the platform's feeds that stopped for want of a login and, with `refused`, of a working one."""
        stopped = "(needs_login = 1 OR last_error_auth = 1)" if refused else "needs_login = 1"
        with self._lock:
            self._conn.execute(
                f"UPDATE watch_feeds SET next_check_at = ? WHERE {stopped} "
                "AND profile_id IN (SELECT id FROM watched_profiles WHERE platform = ?)",
                (at, platform),
            )
            self._conn.commit()

    def reschedule_profile(self, profile_id: int, at: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE watch_feeds SET next_check_at = ? WHERE profile_id = ?", (at, profile_id))
            self._conn.commit()

    def save_check(
        self,
        feed_id: int,
        *,
        now: str,
        next_check_at: str,
        failures: int,
        last_error: str | None,
        last_error_auth: bool,
        needs_login: bool,
        error_notified: bool,
        baseline_done: bool,
        success: bool,
    ) -> Feed | None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE watch_feeds
                SET last_checked_at = ?,
                    last_success_at = CASE WHEN ? THEN ? ELSE last_success_at END,
                    next_check_at = ?, failures = ?, last_error = ?, last_error_auth = ?,
                    needs_login = ?, error_notified = ?, baseline_done = ?
                WHERE id = ?
                """,
                (
                    now, int(success), now, next_check_at, failures, last_error, int(last_error_auth),
                    int(needs_login), int(error_notified), int(baseline_done), feed_id,
                ),
            )
            self._conn.commit()
            return self.get_feed(feed_id)

    # Items

    def known_keys(self, profile_id: int, kind: FeedKind) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT item_key FROM watch_items WHERE profile_id = ? AND kind = ?", (profile_id, kind)
            ).fetchall()
            return {row[0] for row in rows}

    def last_key(self, profile_id: int, kind: FeedKind) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT item_key FROM watch_items WHERE profile_id = ? AND kind = ? ORDER BY id DESC LIMIT 1",
                (profile_id, kind),
            ).fetchone()
            return row[0] if row else None

    def add_items(self, profile_id: int, items: list[NewItem], state: ItemState, now: str) -> list[Item]:
        added: list[Item] = []
        with self._lock:
            if self.get_profile(profile_id) is None:
                return []
            for item in items:
                cursor = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO watch_items
                        (profile_id, item_key, kind, url, caption, thumbnail, item_date, first_seen_at, state)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (profile_id, item.key, item.kind, item.url, item.caption, item.thumbnail, item.item_date, now, state),
                )
                if cursor.rowcount:
                    row = self._conn.execute("SELECT * FROM watch_items WHERE id = ?", (cursor.lastrowid,)).fetchone()
                    added.append(_item(row))
            self._conn.commit()
        return added

    def pending_items(self) -> list[Item]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM watch_items WHERE state = 'pending' ORDER BY id").fetchall()
            return [_item(row) for row in rows]

    def drop_pending(self, platform: Platform) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE watch_items SET state = 'dropped' WHERE state = 'pending' "
                "AND profile_id IN (SELECT id FROM watched_profiles WHERE platform = ?)",
                (platform,),
            )
            self._conn.commit()

    def set_state(self, item_ids: list[int], state: ItemState, now: str | None) -> None:
        if not item_ids:
            return
        marks = _marks(item_ids)
        with self._lock:
            if state == "notified":
                self._conn.execute(
                    f"UPDATE watch_items SET state = ?, notified_at = ? WHERE id IN ({marks})",
                    (state, now, *item_ids),
                )
            else:
                self._conn.execute(f"UPDATE watch_items SET state = ? WHERE id IN ({marks})", (state, *item_ids))
            self._conn.commit()

    def max_item_id(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT MAX(id) FROM watch_items").fetchone()
            return int(row[0] or 0)

    def items_after(self, after_id: int, limit: int) -> list[Item]:
        """Found items (not the silent baseline, not dropped) after an id, oldest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM watch_items WHERE id > ? AND state IN ('pending', 'notified', 'logged') "
                "ORDER BY id LIMIT ?",
                (after_id, limit),
            ).fetchall()
            return [_item(row) for row in rows]

    def recent_items(self, profile_id: int, limit: int) -> list[Item]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM watch_items WHERE profile_id = ? AND state != 'silent' "
                "ORDER BY first_seen_at DESC, id DESC LIMIT ?",
                (profile_id, limit),
            ).fetchall()
            return [_item(row) for row in rows]

    def prune(self, now: datetime) -> None:
        cutoff = (now - timedelta(days=STORY_KEEP_DAYS)).isoformat(timespec="seconds")
        with self._lock:
            self._conn.execute("DELETE FROM watch_items WHERE kind = 'stories' AND first_seen_at < ?", (cutoff,))
            self._conn.execute(
                """
                DELETE FROM watch_items WHERE kind = 'posts' AND id IN (
                    SELECT id FROM (
                        SELECT id, ROW_NUMBER() OVER (
                            PARTITION BY profile_id ORDER BY first_seen_at DESC, id DESC
                        ) AS rank
                        FROM watch_items WHERE kind = 'posts'
                    ) WHERE rank > ?
                )
                """,
                (POSTS_KEEP,),
            )
            self._conn.commit()
