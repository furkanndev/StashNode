"""Profile links, platforms and the feeds watched on each."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote, unquote, urlsplit

from app.url_utils import UnsupportedURLError, _extract_first_url, _strip_host_prefix

Platform = Literal["instagram", "x", "tiktok", "youtube"]
FeedKind = Literal["posts", "stories", "avatar"]

WATCHED_PLATFORMS: tuple[Platform, ...] = ("instagram", "x", "tiktok", "youtube")
# Every other platform is only ever read signed out.
COOKIE_PLATFORMS: tuple[Platform, ...] = ("instagram",)
# Checked at their own, shorter interval. Never one that uses a cookie: its account would pay for it.
FAST_PLATFORMS: tuple[Platform, ...] = ("x", "youtube")

PLATFORM_LABEL: dict[str, str] = {"instagram": "Instagram", "x": "X", "tiktok": "TikTok", "youtube": "YouTube"}

_PROFILE_HINT = (
    "Profil linki girin (ör. instagram.com/kullanici, x.com/kullanici, tiktok.com/@kullanici, youtube.com/@kanal)."
)

_HOSTS: dict[str, Platform] = {
    "instagram.com": "instagram",
    "x.com": "x",
    "twitter.com": "x",
    "tiktok.com": "tiktok",
    "youtube.com": "youtube",
}
_INSTAGRAM_RESERVED = {
    "p", "reel", "reels", "tv", "stories", "explore", "accounts",
    "direct", "about", "developer", "legal", "web", "your_activity", "emails",
}
_INSTAGRAM_POST_TABS = {"p", "reel", "tv"}  # instagram.com/<user>/p/<code>/ is a post
_X_RESERVED = {
    "home", "i", "search", "explore", "settings", "messages", "notifications",
    "compose", "bookmarks", "hashtag", "jobs", "intent", "share", "login", "signup", "tos", "privacy",
    "lists", "communities", "premium",
}
_USERNAME_RE = re.compile(r"^[a-z0-9._]{1,30}$")
_X_USERNAME_RE = re.compile(r"^[a-z0-9_]{1,15}$")
_YOUTUBE_NAME_RE = re.compile(r"""^[^\s/\\?#@%&+<>"']{1,60}$""")  # handles can use any alphabet
_YOUTUBE_CHANNEL_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")


class ProfileURLError(ValueError):
    """The text is not a profile link of a watched platform; the message is shown to the user."""


@dataclass(frozen=True)
class ProfileRef:
    platform: Platform
    username: str


def _youtube_name(parts: list[str]) -> str | None:
    """How a channel is stored: "name" for @name, else "channel/UC…", "c/name" or "user/name"."""
    try:
        parts = [unquote(part, errors="strict") for part in parts[:2]]
    except UnicodeDecodeError:
        return None
    if parts[0].startswith("@"):
        name = parts[0][1:].lower()
        return name if _YOUTUBE_NAME_RE.match(name) else None
    form = parts[0].lower()
    if len(parts) < 2 or form not in {"channel", "c", "user"}:
        return None
    if form == "channel":
        return f"channel/{parts[1]}" if _YOUTUBE_CHANNEL_RE.match(parts[1]) else None
    name = parts[1].lower()
    return f"{form}/{name}" if _YOUTUBE_NAME_RE.match(name) else None


def parse_profile_url(raw: str) -> ProfileRef:
    text = (raw or "").strip()
    if text and "://" not in text:
        text = "https://" + text
    try:
        url = _extract_first_url(text)
    except UnsupportedURLError as exc:
        raise ProfileURLError(_PROFILE_HINT) from exc

    split = urlsplit(url)
    platform = _HOSTS.get(_strip_host_prefix(split.hostname or ""))
    parts = [part for part in split.path.split("/") if part]
    if platform is None or not parts:
        raise ProfileURLError(_PROFILE_HINT)

    if platform == "youtube":
        channel = _youtube_name(parts)
        if channel is None:
            raise ProfileURLError(_PROFILE_HINT)
        return ProfileRef(platform, channel)

    first = parts[0].lower()
    if platform == "instagram":
        is_post = len(parts) > 1 and parts[1].lower() in _INSTAGRAM_POST_TABS
        username = first if first not in _INSTAGRAM_RESERVED and not is_post else ""
        valid = _USERNAME_RE
    elif platform == "x":
        if first in _X_RESERVED or (len(parts) > 1 and parts[1].lower() == "status"):
            raise ProfileURLError(_PROFILE_HINT)
        username, valid = first, _X_USERNAME_RE
    else:
        if not first.startswith("@") or (len(parts) > 1 and parts[1].lower() in {"video", "photo"}):
            raise ProfileURLError(_PROFILE_HINT)
        username, valid = first[1:], _USERNAME_RE

    if not valid.match(username):
        raise ProfileURLError(_PROFILE_HINT)
    return ProfileRef(platform, username)


def feeds_for(platform: Platform) -> tuple[FeedKind, ...]:
    if platform == "instagram":  # shows no profile photo without a login
        return ("posts", "stories")
    return ("posts", "stories", "avatar") if platform == "tiktok" else ("posts", "avatar")


def feed_requires_cookie(platform: Platform, feed: FeedKind) -> bool:
    return (platform, feed) == ("instagram", "stories")


def profile_url(platform: Platform, username: str) -> str:
    return {
        "instagram": f"https://www.instagram.com/{username}/",
        "x": f"https://x.com/{username}",
        "tiktok": f"https://www.tiktok.com/@{username}",
        "youtube": "https://www.youtube.com/" + quote(username if "/" in username else f"@{username}", safe="/@"),
    }[platform]


def feed_source_url(platform: Platform, username: str, feed: FeedKind) -> str:
    """The link handed to gallery-dl to list a feed."""
    if platform == "instagram":
        if feed == "stories":
            return f"https://www.instagram.com/stories/{username}/"
        return f"https://www.instagram.com/{username}/posts/"
    if platform == "x":
        if feed == "avatar":
            return f"https://x.com/{username}/photo"
        return f"https://x.com/{username}/posts"  # /tweets adds the replies, which X shows only after a login
    return f"https://www.tiktok.com/@{username}/{feed}"


def display_name(platform: Platform, username: str) -> str:
    """The name as shown: "@name", or the bare name of a YouTube channel stored by another link form."""
    if platform == "youtube" and "/" in username:
        return username.split("/", 1)[1]
    return f"@{username}"
