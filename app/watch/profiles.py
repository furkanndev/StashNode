"""Profile links, platforms and the feeds watched on each."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from app.url_utils import UnsupportedURLError, _extract_first_url, _strip_host_prefix

Platform = Literal["instagram", "x", "tiktok"]
FeedKind = Literal["posts", "stories"]

WATCHED_PLATFORMS: tuple[Platform, ...] = ("instagram", "x", "tiktok")
# Every other platform is only ever read signed out.
COOKIE_PLATFORMS: tuple[Platform, ...] = ("instagram",)

PLATFORM_LABEL: dict[str, str] = {"instagram": "Instagram", "x": "X", "tiktok": "TikTok"}

_PROFILE_HINT = "Profil linki girin (ör. instagram.com/kullanici, x.com/kullanici, tiktok.com/@kullanici)."

_HOSTS: dict[str, Platform] = {
    "instagram.com": "instagram",
    "x.com": "x",
    "twitter.com": "x",
    "tiktok.com": "tiktok",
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


class ProfileURLError(ValueError):
    """The text is not a profile link of a watched platform; the message is shown to the user."""


@dataclass(frozen=True)
class ProfileRef:
    platform: Platform
    username: str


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
    return ("posts",) if platform == "x" else ("posts", "stories")


def feed_requires_cookie(platform: Platform, feed: FeedKind) -> bool:
    return (platform, feed) == ("instagram", "stories")


def profile_url(platform: Platform, username: str) -> str:
    return {
        "instagram": f"https://www.instagram.com/{username}/",
        "x": f"https://x.com/{username}",
        "tiktok": f"https://www.tiktok.com/@{username}",
    }[platform]


def feed_source_url(platform: Platform, username: str, feed: FeedKind) -> str:
    """The link handed to gallery-dl to list a feed."""
    if platform == "instagram":
        if feed == "stories":
            return f"https://www.instagram.com/stories/{username}/"
        return f"https://www.instagram.com/{username}/posts/"
    if platform == "x":
        return f"https://x.com/{username}/tweets"
    return f"https://www.tiktok.com/@{username}/{feed}"
