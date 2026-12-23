"""Settings entered on the web page, and the password that protects them.

They live in the same SQLite file as the jobs and win over the environment. The file is not
encrypted: like the compose file, it is readable to whoever can read the server's disk.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from app.config import Settings, load_settings

MIN_PASSWORD_LENGTH = 8
SESSION_SECONDS = 12 * 3600
MAX_WRONG_LOGINS = 5
LOCK_SECONDS = 60
PASSWORD_KEY = "password.hash"
WATCH_OFF_KEY = "watch_platforms.off"  # not in GROUPS: saving the watch group rewrites all of it

# group -> field -> attribute of Settings
GROUPS: dict[str, dict[str, str]] = {
    "ntfy": {"url": "ntfy_url", "topic": "ntfy_topic", "token": "ntfy_token"},
    "telegram": {"bot_token": "telegram_bot_token", "chat_id": "telegram_chat_id"},
    "watch": {
        "enabled": "watch_enabled",
        "interval_minutes": "watch_interval_minutes",
        "fast_interval_minutes": "watch_fast_interval_minutes",
    },
}
_CONVERT: dict[str, Callable[[str], Any]] = {
    "watch_enabled": lambda value: value == "1",
    "watch_interval_minutes": int,
    "watch_fast_interval_minutes": int,
}


class PasswordAlreadySet(Exception):
    """A settings password exists; it is only replaced after a reset on the server."""


class LoginLocked(Exception):
    """Too many wrong passwords; logging in is closed for a moment."""


class SettingsStore:
    """Thread-safe key/value table; keys look like "ntfy.url"."""

    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=30.0)
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
            return row[0] if row else None

    def set(self, key: str, value: str | None) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM app_settings WHERE key = ?", (key,))
            if value is not None:
                self._conn.execute("INSERT INTO app_settings (key, value) VALUES (?, ?)", (key, value))

    def watch_off(self) -> frozenset[str]:
        """Platforms whose profile watch is switched off."""
        return frozenset(filter(None, (self.get(WATCH_OFF_KEY) or "").split(",")))

    def set_watch_platform(self, platform: str, enabled: bool) -> None:
        with self._lock:
            off = self.watch_off() - {platform} if enabled else self.watch_off() | {platform}
            self.set(WATCH_OFF_KEY, ",".join(sorted(off)) or None)

    def group(self, group: str) -> dict[str, str] | None:
        """The saved fields of a group, or None when it was never saved here."""
        values = {field: self.get(f"{group}.{field}") for field in GROUPS[group]}
        saved = {field: value for field, value in values.items() if value is not None}
        return saved or None

    def set_group(self, group: str, values: dict[str, str | None]) -> None:
        with self._lock, self._conn:
            self._delete_group(group)
            self._conn.executemany(
                "INSERT INTO app_settings (key, value) VALUES (?, ?)",
                [(f"{group}.{field}", values[field]) for field in GROUPS[group] if values.get(field) is not None],
            )

    def clear_group(self, group: str) -> None:
        with self._lock, self._conn:
            self._delete_group(group)

    def _delete_group(self, group: str) -> None:
        self._conn.executemany(
            "DELETE FROM app_settings WHERE key = ?", [(f"{group}.{field}",) for field in GROUPS[group]]
        )


def effective_settings(base: Settings, store: SettingsStore) -> Settings:
    """The environment's settings with every saved group laid over them, whole."""
    changes: dict[str, Any] = {}
    for group, fields in GROUPS.items():
        saved = store.group(group)
        if saved is None:
            continue
        for field, attribute in fields.items():
            value = saved.get(field)
            if value is not None:
                changes[attribute] = _CONVERT.get(attribute, str)(value)
            elif attribute not in _CONVERT:
                changes[attribute] = None
    return replace(base, **changes) if changes else base


def _digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)


class SettingsAuth:
    """The settings password and the sessions opened with it (kept in memory)."""

    def __init__(self, store: SettingsStore, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._store = store
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, tuple[float, str]] = {}  # token -> (expiry, password hash it was opened with)
        self._wrong = 0
        self._locked_until: float | None = None

    def password_set(self) -> bool:
        return self._store.get(PASSWORD_KEY) is not None

    def set_password(self, password: str) -> str:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"Parola en az {MIN_PASSWORD_LENGTH} karakter olmalı.")
        with self._lock:
            if self.password_set():
                raise PasswordAlreadySet
            salt = secrets.token_bytes(16)
            stored = f"{salt.hex()}:{_digest(password, salt).hex()}"
            self._store.set(PASSWORD_KEY, stored)
            return self._open(stored)

    def login(self, password: str) -> str | None:
        with self._lock:
            now = self._clock()
            if self._locked_until is not None:
                if now < self._locked_until:
                    raise LoginLocked
                self._locked_until, self._wrong = None, 0
            stored = self._store.get(PASSWORD_KEY)
            if stored is None:
                return None
            salt, _, digest = stored.partition(":")
            if hmac.compare_digest(_digest(password, bytes.fromhex(salt)), bytes.fromhex(digest)):
                self._wrong = 0
                return self._open(stored)
            self._wrong += 1
            if self._wrong >= MAX_WRONG_LOGINS:
                self._locked_until = now + LOCK_SECONDS
            return None

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return False
            expires, opened_with = session
            # A reset on the server changes the stored hash, which ends the sessions opened before.
            if self._clock() >= expires or opened_with != self._store.get(PASSWORD_KEY):
                del self._sessions[token]
                return False
            return True

    def _open(self, stored: str) -> str:
        now = self._clock()
        self._sessions = {token: s for token, s in self._sessions.items() if s[0] > now}
        token = secrets.token_urlsafe(32)
        self._sessions[token] = (now + SESSION_SECONDS, stored)
        return token


def main(argv: list[str]) -> int:
    if argv != ["reset-password"]:
        print("Kullanım: python -m app.settings_store reset-password")
        return 2
    store = SettingsStore(load_settings().db_path)
    try:
        store.set(PASSWORD_KEY, None)
    finally:
        store.close()
    print("Ayarlar parolası silindi. Web sayfasındaki Ayarlar sekmesinden yenisini belirleyin.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
