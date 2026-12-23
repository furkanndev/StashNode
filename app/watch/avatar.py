"""Has an account's profile photo changed? Read without a login, twice a day."""

from __future__ import annotations

import hashlib
import html
import http.client
import re
import urllib.error
from datetime import timedelta
from typing import Callable
from urllib.parse import urlsplit

from app.watch.detect import FeedEntry, FeedFetchError
from app.watch.profiles import Platform, profile_url
from app.watch.youtube import _open as open_url

AVATAR_INTERVAL = timedelta(hours=12)

_OG_IMAGE_RE = re.compile(r'<meta property="og:image" content="([^"]+)"')


def _read(url: str, opener: Callable[[str], bytes] | None) -> bytes:
    if not url.startswith("https://"):
        raise FeedFetchError("Profil fotoğrafının adresi okunamadı", auth=False)
    try:
        data = (opener or open_url)(url)
    except urllib.error.HTTPError as exc:
        raise FeedFetchError(f"Profil fotoğrafı alınamadı: HTTP {exc.code}", auth=False) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise FeedFetchError(f"Profil fotoğrafı alınamadı: {exc or exc.__class__.__name__}", auth=False) from exc
    if not data:
        raise FeedFetchError("Profil fotoğrafı boş geldi", auth=False)
    return data


def _picture_id(url: str) -> str:
    """The part of the address that names the upload; host, size and signature vary by request."""
    return re.split("[~=]", urlsplit(url).path.rsplit("/", 1)[-1])[0]


def avatar_entry(
    platform: Platform, username: str, url: str, *, opener: Callable[[str], bytes] | None = None
) -> FeedEntry:
    digest = hashlib.sha256(_read(url, opener)).hexdigest()[:32]
    return FeedEntry(
        key=f"avatar:{_picture_id(url)}:{digest}",
        kind="avatar",
        url=profile_url(platform, username),
        caption=None,
        thumbnail=url,
        date=None,
    )


def same_avatar(key: str, other: str) -> bool:
    """One photo can come from a new address, and one address can be compressed anew: a change is both."""
    _, picture, digest = key.split("@")[0].split(":")
    _, other_picture, other_digest = other.split("@")[0].split(":")
    return picture == other_picture or digest == other_digest


def youtube_avatar_url(username: str) -> str:
    page = _read(profile_url("youtube", username), None).decode("utf-8", errors="replace")
    match = _OG_IMAGE_RE.search(page)
    if match is None:
        raise FeedFetchError("Profil fotoğrafı kanal sayfasında bulunamadı", auth=False)
    return html.unescape(match.group(1))
