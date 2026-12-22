"""List a YouTube channel's newest videos from its public feed; no login and no gallery-dl."""

from __future__ import annotations

import http.client
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Callable

from app.watch.detect import FeedEntry, FeedFetchError, as_utc
from app.watch.profiles import profile_url

Opener = Callable[[str], bytes]

_FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id="
_TIMEOUT_SECONDS = 20
_MAX_BYTES = 10_000_000
_CHANNEL_ID_RE = re.compile(
    r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"|"externalId":"(UC[\w-]{22})"'
)
_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "media": "http://search.yahoo.com/mrss/",
    "yt": "http://www.youtube.com/xml/schemas/2015",
}


def _open(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
        return response.read(_MAX_BYTES)


def _get(opener: Opener, url: str) -> bytes:
    try:
        return opener(url)
    except urllib.error.HTTPError as exc:
        message = "YouTube kanalı bulunamadı" if exc.code == 404 else f"YouTube HTTP {exc.code} döndürdü"
        raise FeedFetchError(message, auth=False) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise FeedFetchError(f"YouTube'a ulaşılamadı: {exc or exc.__class__.__name__}", auth=False) from exc


def _find_channel_id(username: str, opener: Opener) -> str:
    if username.startswith("channel/"):
        return username.removeprefix("channel/")
    page = _get(opener, profile_url("youtube", username)).decode("utf-8", errors="replace")
    match = _CHANNEL_ID_RE.search(page)
    if match is None:
        raise FeedFetchError("YouTube kanal numarası sayfada bulunamadı", auth=False)
    return match.group(1) or match.group(2)


def _entry(node: ET.Element) -> FeedEntry | None:
    video_id = node.findtext("yt:videoId", namespaces=_NS)
    if not video_id:
        return None
    link = node.find("atom:link", _NS)
    url = link.get("href", "") if link is not None else ""
    if not url.startswith("https://www.youtube.com/"):
        url = f"https://www.youtube.com/watch?v={video_id}"
    thumbnail = node.find("media:group/media:thumbnail", _NS)
    try:
        date = as_utc(datetime.fromisoformat(node.findtext("atom:published", "", _NS)))
    except ValueError:
        date = None
    return FeedEntry(
        key=f"posts:{video_id}",
        kind="posts",
        url=url,
        caption=(node.findtext("atom:title", "", _NS)).strip() or None,
        thumbnail=thumbnail.get("url") if thumbnail is not None else None,
        date=date,
    )


def fetch_youtube(username: str, *, opener: Opener | None = None, channel_ids: dict[str, str]) -> list[FeedEntry]:
    """`channel_ids` remembers each channel's number, so its (large) page is read only once."""
    opener = opener or _open
    channel_id = channel_ids.get(username) or _find_channel_id(username, opener)
    channel_ids[username] = channel_id
    try:
        root = ET.fromstring(_get(opener, _FEED_URL + channel_id))
    except FeedFetchError:
        channel_ids.pop(username, None)  # the name may belong to another channel by now
        raise
    except ET.ParseError as exc:
        raise FeedFetchError("YouTube akışı okunamadı", auth=False) from exc
    return [entry for node in root.findall("atom:entry", _NS) if (entry := _entry(node)) is not None]
