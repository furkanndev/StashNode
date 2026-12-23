"""List the newest items of a profile feed with gallery-dl, without downloading anything."""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

import gallery_dl.config
import gallery_dl.extractor
import gallery_dl.job
import gallery_dl.util

from app.downloader import (
    _GALLERY_DL_LOCK,
    _ScopedLogCapture,
    _invalidate_gdl_memory_cache_if_needed,
    looks_like_auth_error,
)
from app.watch.avatar import avatar_entry, youtube_avatar_url
from app.watch.detect import FETCH_LIMIT, FeedEntry, FeedFetchError, as_utc
from app.watch.profiles import FeedKind, Platform, feed_source_url
from app.watch.youtube import fetch_youtube

logger = logging.getLogger("stashnode.watch")

Fetcher = Callable[[Platform, str, FeedKind, "Path | None"], list[FeedEntry]]

_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
_TIKTOK_POST_RE = re.compile(r"/@[^/]+/(video|photo)/(\d+)")
_GDL_LOGGERS = ("instagram", "twitter", "tiktok", "gallery-dl", "extractor", "job")


_EMPTY_FEED_MARKERS = ("could not extract any",)
_RATE_LIMIT_MARKERS = ("429", "rate-limit", "rate limit", "too many requests")


def is_rate_limit(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _RATE_LIMIT_MARKERS)


def classify_failure(platform: Platform, kind: FeedKind, message: str, *, used_cookie: bool) -> FeedFetchError | None:
    """The error to report for a feed that listed nothing, or None when it is just empty."""
    lowered = message.lower()
    if any(marker in lowered for marker in _EMPTY_FEED_MARKERS):
        return None
    auth = looks_like_auth_error(message)
    if platform == "instagram" and not used_cookie and "could not be found" in lowered:
        auth = True  # logged out, Instagram hides profiles that exist
    return FeedFetchError(message[:300], auth=auth)


def classify_messages(
    platform: Platform, kind: FeedKind, messages: list[str], *, used_cookie: bool
) -> FeedFetchError | None:
    """Like classify_failure for every message logged by a run that listed nothing.

    The feed is empty only when every message says so: TikTok logs "could not extract any posts"
    after a page it failed to fetch, and that is an error.
    """
    real = [m for m in messages if not any(marker in m.lower() for marker in _EMPTY_FEED_MARKERS)]
    if not real:
        return None
    return classify_failure(platform, kind, real[0], used_cookie=used_cookie)


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _entry_id(platform: Platform, kind: FeedKind, kw: dict[str, Any]) -> str | None:
    if platform == "instagram":
        value = kw.get("media_id") if kind == "stories" else kw.get("post_id")
    elif platform == "x":
        value = kw.get("tweet_id")
    else:
        value = kw.get("id")
    return str(value) if value not in (None, "") else None


def _entry_url(platform: Platform, username: str, kind: FeedKind, item_id: str, kw: dict[str, Any]) -> str:
    if platform == "instagram":
        if kind == "stories":
            return f"https://www.instagram.com/stories/{username}/{item_id}/"
        shortcode = kw.get("post_shortcode") or kw.get("shortcode")
        return f"https://www.instagram.com/p/{shortcode}/" if shortcode else f"https://www.instagram.com/{username}/"
    if platform == "x":
        return f"https://x.com/{username}/status/{item_id}"
    return f"https://www.tiktok.com/@{username}/video/{item_id}"


def _thumbnail(platform: Platform, kw: dict[str, Any]) -> str | None:
    if platform == "instagram":
        return _text(kw.get("display_url"))
    if platform == "x" and str(kw.get("extension", "")).lower() in _IMAGE_EXTENSIONS:
        return _text(kw.get("_url"))
    return _text(kw.get("thumbnail")) or _text(kw.get("cover"))


def entries_from_kwdicts(
    platform: Platform, username: str, kind: FeedKind, kwdicts: list[dict[str, Any]]
) -> list[FeedEntry]:
    """One entry per post or story; the files of a carousel share one entry."""
    entries: dict[str, FeedEntry] = {}
    for kw in kwdicts:
        item_id = _entry_id(platform, kind, kw)
        if item_id is None:
            continue
        key = f"{kind}:{item_id}"
        if key in entries:
            if entries[key].thumbnail is None and (thumbnail := _thumbnail(platform, kw)):
                entries[key] = replace(entries[key], thumbnail=thumbnail)
            continue
        date = kw.get("date")
        entries[key] = FeedEntry(
            key=key,
            kind=kind,
            url=_entry_url(platform, username, kind, item_id, kw),
            caption=None if kind == "stories" else _text(kw.get("description") or kw.get("content") or kw.get("desc")),
            thumbnail=_thumbnail(platform, kw),
            # gallery-dl's "no date" is a falsy NullDatetime(1, 1, 1).
            date=as_utc(date) if isinstance(date, datetime) and date else None,
        )
    return list(entries.values())


def tiktok_entries_from_urls(username: str, kind: FeedKind, urls: list[str]) -> list[FeedEntry]:
    """Entries from the links of TikTok's post list, without opening each post."""
    entries: dict[str, FeedEntry] = {}
    for url in urls:
        match = _TIKTOK_POST_RE.search(url)
        if match is None:
            continue
        media, item_id = match.groups()
        key = f"{kind}:{item_id}"
        if key not in entries:
            entries[key] = FeedEntry(
                key=key,
                kind=kind,
                url=f"https://www.tiktok.com/@{username}/{media}/{item_id}",
                caption=None,
                thumbnail=None,
                # The top 32 bits of a TikTok id are its creation time.
                date=datetime.fromtimestamp(int(item_id) >> 32, tz=timezone.utc),
            )
    return list(entries.values())


class _ListJob(gallery_dl.job.Job):
    """Collects file metadata and downloads nothing."""

    def __init__(self, extr: Any, collected: list[dict[str, Any]]) -> None:
        super().__init__(extr)
        self._collected = collected

    def handle_url(self, url: str, kwdict: dict[str, Any]) -> None:
        self._collected.append({**kwdict, "_url": url})

    def handle_directory(self, kwdict: dict[str, Any]) -> None:
        # A text-only tweet comes as a directory with no file.
        self._collected.append(dict(kwdict))

    def handle_queue(self, url: str, kwdict: dict[str, Any]) -> None:
        pass


@contextmanager
def _gallery_dl(platform: Platform, cookie_file: Path | None, cache_path: Path) -> Iterator[_ScopedLogCapture]:
    """gallery-dl to ourselves, set up for a quick look; gives what it logs."""
    capture = _ScopedLogCapture()
    loggers = [logging.getLogger(name) for name in _GDL_LOGGERS]
    with _GALLERY_DL_LOCK:
        gallery_dl.util.FLAGS.clear()
        gallery_dl.config.clear()
        try:
            gallery_dl.config.set(("cache",), "file", str(cache_path))
            _invalidate_gdl_memory_cache_if_needed(platform, cookie_file)
            gallery_dl.config.set(("output",), "mode", "null")
            gallery_dl.config.set(("extractor",), "post-range", f"1-{FETCH_LIMIT}")
            gallery_dl.config.set(("extractor",), "cookies-update", False)
            # Watch holds the lock downloads need: fail fast and let its own backoff retry.
            gallery_dl.config.set(("extractor",), "retries", 1)
            gallery_dl.config.set(("extractor",), "timeout", 20)
            gallery_dl.config.set(("extractor",), "sleep-429", 5)
            gallery_dl.config.set(("extractor", "twitter"), "ratelimit", "abort")
            gallery_dl.config.set(("extractor", "instagram"), "user-cache", False)
            gallery_dl.config.set(("extractor", "twitter"), "text-tweets", True)
            gallery_dl.config.set(("extractor", "twitter"), "retweets", False)
            gallery_dl.config.set(("extractor", "twitter"), "replies", False)
            gallery_dl.config.set(("extractor", "tiktok"), "tiktok-range", f"1-{FETCH_LIMIT}")
            if cookie_file is not None:
                gallery_dl.config.set(("extractor",), "cookies", str(cookie_file))
            for log_obj in loggers:
                log_obj.addHandler(capture)
            yield capture
        finally:
            for log_obj in loggers:
                log_obj.removeHandler(capture)
            gallery_dl.util.FLAGS.clear()
            gallery_dl.config.clear()


def _extractor(url: str) -> Any:
    extr = gallery_dl.extractor.find(url)
    if extr is None:
        raise FeedFetchError(f"Desteklenmeyen akış: {url}", auth=False)
    return extr


def fetch_feed(
    platform: Platform, username: str, kind: FeedKind, cookie_file: Path | None, *, cache_path: Path
) -> list[FeedEntry]:
    collected: list[dict[str, Any]] = []
    collected_urls: list[str] = []

    with _gallery_dl(platform, cookie_file, cache_path) as capture:
        extr = _extractor(feed_source_url(platform, username, kind))
        if platform == "tiktok":
            # TikTok's extractor opens every post page (often refused); the list alone has the ids.
            try:
                extr.initialize()
                urls = [str(url) for url in extr.posts()]
            except Exception as exc:
                error = classify_messages(
                    platform, kind, [*capture.messages, str(exc) or exc.__class__.__name__],
                    used_cookie=cookie_file is not None,
                )
                if error is not None:
                    raise error from exc
                urls = []
            collected_urls = urls
            status = 0
        else:
            status = int(_ListJob(extr, collected).run() or 0)

    if platform == "tiktok":
        entries = tiktok_entries_from_urls(username, kind, collected_urls)
    else:
        entries = entries_from_kwdicts(platform, username, kind, collected)
    if not entries:
        _raise_failure(platform, kind, status, capture.messages, used_cookie=cookie_file is not None)
    return entries


def _raise_failure(platform: Platform, kind: FeedKind, status: int, messages: list[str], *, used_cookie: bool) -> None:
    """A run that listed nothing: an error, unless it only says there is nothing."""
    if not status and not messages:
        return
    error = classify_messages(
        platform, kind, messages or [f"gallery-dl durum kodu {status}"], used_cookie=used_cookie
    )
    if error is not None:
        raise error


def list_avatar(platform: Platform, username: str, *, cache_path: Path) -> list[str]:
    """Address of the profile photo; none for an X account that never set one."""
    collected: list[dict[str, Any]] = []
    with _gallery_dl(platform, None, cache_path) as capture:
        status = int(_ListJob(_extractor(feed_source_url(platform, username, "avatar")), collected).run() or 0)
    urls = [kw["_url"] for kw in collected if "_url" in kw]
    if not urls:
        _raise_failure(platform, "avatar", status, capture.messages, used_cookie=False)
        if platform != "x":  # everywhere else even an account without a photo shows one
            raise FeedFetchError("Profil fotoğrafı bulunamadı", auth=False)
    return urls[:1]


def make_fetcher(cache_path: Path) -> Fetcher:
    channel_ids: dict[str, str] = {}

    def fetch(platform: Platform, username: str, kind: FeedKind, cookie_file: Path | None) -> list[FeedEntry]:
        if kind == "avatar":
            if platform == "youtube":
                urls = [youtube_avatar_url(username)]
            else:
                urls = list_avatar(platform, username, cache_path=cache_path)
            return [avatar_entry(platform, username, url) for url in urls]
        if platform == "youtube":
            return fetch_youtube(username, channel_ids=channel_ids)
        return fetch_feed(platform, username, kind, cookie_file, cache_path=cache_path)

    return fetch
