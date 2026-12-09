"""URL validation, normalization, platform detection, and Samba-safe filenames."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import parse_qs, urlsplit

Platform = Literal["instagram", "x", "tiktok", "facebook", "youtube"]
MediaKind = Literal["reel", "post", "story", "share"]

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_INSTAGRAM_HOSTS = {"instagram.com", "instagr.am"}
_X_HOSTS = {"x.com", "twitter.com", "vxtwitter.com", "fxtwitter.com", "fixupx.com", "fixvx.com"}
_TIKTOK_HOSTS = {"tiktok.com"}
_TIKTOK_SHORT_HOSTS = {"vm.tiktok.com", "vt.tiktok.com"}
_FACEBOOK_HOSTS = {"facebook.com"}
_FACEBOOK_SHORT_HOSTS = {"fb.watch"}
_YOUTUBE_HOSTS = {"youtube.com", "music.youtube.com", "youtu.be"}
_YOUTUBE_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
_RESERVED_SMB_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class UnsupportedURLError(ValueError):
    """Raised when input is not a valid supported media URL."""


@dataclass(frozen=True)
class ParsedMediaURL:
    """Normalized URL metadata."""

    raw_url: str
    canonical_url: str
    platform: Platform
    media_kind: MediaKind = "post"
    is_dynamic: bool = False


def _extract_first_url(raw_input: str) -> str:
    text = (raw_input or "").strip()
    if not text:
        raise UnsupportedURLError("URL boş olamaz.")

    match = _URL_RE.search(text)
    if not match:
        raise UnsupportedURLError("Geçerli bir http/https bağlantısı bulunamadı.")

    # Strip common trailing punctuation when shared alongside prose text.
    return match.group(0).rstrip(".,);!]>'\"")


def _strip_host_prefix(hostname: str) -> str:
    host = hostname.lower().rstrip(".")
    for prefix in ("www.", "m.", "mobile.", "web.", "mbasic.", "touch."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    return host


def _extract_digits_id(raw_value: str) -> str | None:
    """Extract numeric media ID (stripping optional '_<userid>' mobile suffix)."""
    head = raw_value.split("_", 1)[0]
    return head if head.isdigit() else None


def _normalize_instagram(parts: list[str], query: str) -> tuple[str, MediaKind, bool]:
    if not parts:
        raise UnsupportedURLError("Geçerli bir Instagram gönderi, reel veya hikaye bağlantısı değil.")

    # Handle mobile share links like /share/reel/<token>, /share/p/<token>, or /share/<token>
    if parts[0] == "share" and len(parts) >= 2:
        if len(parts) >= 3 and parts[1] not in {"reel", "reels", "p", "tv"}:
            raise UnsupportedURLError("Desteklenen bir Instagram paylaşım bağlantısı değil.")
        clean_path = "/".join(parts)
        return f"https://www.instagram.com/{clean_path}/", "share", False

    # Handle highlight share links: /s/aGlnaGxpZ2h0...?story_media_id=<id>
    # Note: gallery-dl expects NO trailing slash before `?story_media_id=`.
    if parts[0] == "s" and len(parts) >= 2 and parts[1].startswith("aGlnaGxpZ2h0"):
        qs = parse_qs(query)
        raw_media_id = qs.get("story_media_id", [None])[0]
        media_id = _extract_digits_id(raw_media_id) if raw_media_id else None
        if media_id:
            return f"https://www.instagram.com/s/{parts[1]}?story_media_id={media_id}", "story", False
        return f"https://www.instagram.com/s/{parts[1]}", "story", True

    # Handle /reel/<id>, /reels/<id>, /p/<id>, /tv/<id> (exclude /reels/audio/<id>)
    if parts[0] in {"reel", "reels", "p", "tv"} and len(parts) >= 2:
        if parts[0] in {"reel", "reels"} and parts[1] == "audio":
            raise UnsupportedURLError("Instagram ses sayfaları desteklenmiyor; reel veya gönderi bağlantısı gönderin.")
        kind = "reel" if parts[0] == "reels" else parts[0]
        media_kind: MediaKind = "post" if kind == "p" else "reel"
        return f"https://www.instagram.com/{kind}/{parts[1]}/", media_kind, False

    # Handle /<username>/reel/<id>, /<username>/reels/<id>, /<username>/p/<id>, /<username>/tv/<id>
    if len(parts) >= 3 and parts[1] in {"reel", "reels", "p", "tv"}:
        kind = "reel" if parts[1] == "reels" else parts[1]
        media_kind = "post" if kind == "p" else "reel"
        return f"https://www.instagram.com/{kind}/{parts[2]}/", media_kind, False

    # Handle /stories/highlights/<id>/ and /stories/<username>[/<story_id>]/
    if parts[0] == "stories" and len(parts) >= 2:
        target = parts[1].lower()
        if target == "me":
            raise UnsupportedURLError("Kişisel hikaye akışı bağlantısı desteklenmiyor.")
        if target == "highlights":
            if len(parts) < 3 or not parts[2].isdigit():
                raise UnsupportedURLError("Geçerli bir Instagram öne çıkan (highlight) bağlantısı değil.")
            return f"https://www.instagram.com/stories/highlights/{parts[2]}/", "story", True

        if len(parts) >= 3:
            story_id = _extract_digits_id(parts[2])
            if story_id:
                return f"https://www.instagram.com/stories/{target}/{story_id}/", "story", False
            raise UnsupportedURLError("Geçerli bir Instagram hikaye bağlantısı değil.")

        return f"https://www.instagram.com/stories/{target}/", "story", True

    raise UnsupportedURLError("Desteklenen bir Instagram gönderi, reel veya hikaye bağlantısı değil.")


def _normalize_x(parts: list[str]) -> tuple[str, MediaKind, bool]:
    # Handle /<user>/status/<id> with optional /photo/<n> or /video/<n>
    if len(parts) >= 3 and parts[1] == "status" and parts[2].isdigit():
        extra = parts[3:]
        if not extra or (len(extra) == 2 and extra[0] in {"photo", "video"} and extra[1].isdigit()):
            return f"https://x.com/{parts[0]}/status/{parts[2]}", "post", False
        raise UnsupportedURLError("Desteklenen bir X (Twitter) gönderi bağlantısı değil.")

    # Handle /i/web/status/<id>
    if len(parts) >= 4 and parts[0] == "i" and parts[1] == "web" and parts[2] == "status" and parts[3].isdigit():
        extra = parts[4:]
        if not extra or (len(extra) == 2 and extra[0] in {"photo", "video"} and extra[1].isdigit()):
            return f"https://x.com/i/status/{parts[3]}", "post", False
        raise UnsupportedURLError("Desteklenen bir X (Twitter) gönderi bağlantısı değil.")

    # Handle /statuses/<id>
    if len(parts) >= 2 and parts[0] == "statuses" and parts[1].isdigit():
        return f"https://x.com/i/status/{parts[1]}", "post", False

    raise UnsupportedURLError("Desteklenen bir X (Twitter) gönderi bağlantısı değil.")


def _normalize_tiktok(host: str, parts: list[str]) -> tuple[str, MediaKind, bool]:
    if host in _TIKTOK_SHORT_HOSTS:
        if parts and parts[0]:
            return f"https://{host}/{parts[0]}/", "share", False
        raise UnsupportedURLError("Geçerli bir TikTok paylaşım bağlantısı değil.")

    if len(parts) >= 2 and parts[0] == "t" and parts[1]:
        return f"https://www.tiktok.com/t/{parts[1]}/", "share", False

    if len(parts) >= 3 and parts[0].startswith("@") and parts[1] in {"video", "photo"} and parts[2]:
        media_kind: MediaKind = "post" if parts[1] == "photo" else "reel"
        return f"https://www.tiktok.com/{parts[0]}/{parts[1]}/{parts[2]}", media_kind, False

    if len(parts) >= 2 and parts[0] == "v" and parts[1]:
        media_id = parts[1].removesuffix(".html")
        if media_id:
            return f"https://www.tiktok.com/v/{media_id}", "reel", False

    raise UnsupportedURLError("Desteklenen bir TikTok video veya paylaşım bağlantısı değil.")


def _normalize_facebook(host: str, parts: list[str], query: str) -> tuple[str, MediaKind, bool]:
    """Videos (including videos inside posts) are 'reel', single photos 'post'."""
    unsupported = UnsupportedURLError("Desteklenen bir Facebook video, reel, fotoğraf veya paylaşım bağlantısı değil.")
    root = "https://www.facebook.com"
    if not parts:
        raise unsupported

    if host in _FACEBOOK_SHORT_HOSTS:
        return f"https://{host}/{parts[0]}/", "share", False
    if parts[0] == "share" and len(parts) >= 2:
        return f"{root}/{'/'.join(parts)}/", "share", False

    qs = {key: values[0] for key, values in parse_qs(query).items()}
    head = parts[0]

    if head == "reel" and len(parts) >= 2 and parts[1].isdigit():
        return f"{root}/reel/{parts[1]}", "reel", False
    if head in {"watch", "video.php"} and qs.get("v", "").isdigit():
        return f"{root}/watch/?v={qs['v']}", "reel", False
    if head in {"photo", "photo.php"} and qs.get("fbid", "").isdigit():
        return f"{root}/photo/?fbid={qs['fbid']}", "post", False
    if head in {"story.php", "permalink.php"} and qs.get("story_fbid", "").isalnum() and qs.get("id", "").isdigit():
        return f"{root}/permalink.php?story_fbid={qs['story_fbid']}&id={qs['id']}", "reel", False
    if head == "groups" and len(parts) >= 4 and parts[2] in {"posts", "permalink"}:
        return f"{root}/groups/{parts[1]}/{parts[2]}/{parts[-1]}", "reel", False
    if len(parts) >= 3 and parts[1] == "videos" and parts[-1].isdigit():
        return f"{root}/watch/?v={parts[-1]}", "reel", False
    if len(parts) >= 3 and parts[1] == "photos" and parts[-1].isdigit():
        return f"{root}/photo/?fbid={parts[-1]}", "post", False
    if len(parts) >= 3 and parts[1] == "posts":
        return f"{root}/{head}/posts/{parts[-1]}", "reel", False

    raise unsupported


def _normalize_youtube(host: str, parts: list[str], query: str) -> tuple[str, MediaKind, bool]:
    """A single video or Short; playlist, channel and live links are refused."""
    video_id = ""
    if host == "youtu.be":
        video_id = parts[0] if parts else ""
    elif parts == ["watch"]:
        video_id = parse_qs(query).get("v", [""])[0]
    elif len(parts) == 2 and parts[0] == "shorts":
        video_id = parts[1]
    if not _YOUTUBE_ID_RE.fullmatch(video_id):
        raise UnsupportedURLError("Desteklenen bir YouTube video veya Shorts bağlantısı değil.")
    return f"https://www.youtube.com/watch?v={video_id}", "reel", False


def parse_and_normalize_url(raw_input: str) -> ParsedMediaURL:
    """Validate, strip tracking parameters, and classify a supported media URL."""
    extracted = _extract_first_url(raw_input)
    split = urlsplit(extracted)

    if split.scheme.lower() not in {"http", "https"} or not split.hostname:
        raise UnsupportedURLError("Geçerli bir web bağlantısı değil.")

    host = _strip_host_prefix(split.hostname)
    if host.endswith(".facebook.com"):
        host = "facebook.com"  # tr-tr.facebook.com gibi dil alt alan adları
    parts = [segment for segment in split.path.split("/") if segment]

    if host in _INSTAGRAM_HOSTS:
        canonical, media_kind, is_dynamic = _normalize_instagram(parts, split.query)
        return ParsedMediaURL(
            raw_url=extracted,
            canonical_url=canonical,
            platform="instagram",
            media_kind=media_kind,
            is_dynamic=is_dynamic,
        )

    if host in _X_HOSTS:
        canonical, media_kind, is_dynamic = _normalize_x(parts)
        return ParsedMediaURL(
            raw_url=extracted,
            canonical_url=canonical,
            platform="x",
            media_kind=media_kind,
            is_dynamic=is_dynamic,
        )

    if host in _TIKTOK_HOSTS or host in _TIKTOK_SHORT_HOSTS:
        canonical, media_kind, is_dynamic = _normalize_tiktok(host, parts)
        return ParsedMediaURL(
            raw_url=extracted,
            canonical_url=canonical,
            platform="tiktok",
            media_kind=media_kind,
            is_dynamic=is_dynamic,
        )

    if host in _FACEBOOK_HOSTS or host in _FACEBOOK_SHORT_HOSTS:
        canonical, media_kind, is_dynamic = _normalize_facebook(host, parts, split.query)
        return ParsedMediaURL(
            raw_url=extracted,
            canonical_url=canonical,
            platform="facebook",
            media_kind=media_kind,
            is_dynamic=is_dynamic,
        )

    if host in _YOUTUBE_HOSTS:
        canonical, media_kind, is_dynamic = _normalize_youtube(host, parts, split.query)
        return ParsedMediaURL(
            raw_url=extracted,
            canonical_url=canonical,
            platform="youtube",
            media_kind=media_kind,
            is_dynamic=is_dynamic,
        )

    raise UnsupportedURLError("Yalnızca Instagram, X (Twitter), TikTok, Facebook ve YouTube bağlantıları desteklenir.")


def normalize_target_folder(raw_folder: str | None) -> str | None:
    """Validate and sanitize an optional relative target subfolder (e.g. 'medias/tiktok/edits')."""
    if raw_folder is None:
        return None
    text = raw_folder.strip().replace("\\", "/")
    if not text:
        return None
    if "\x00" in text or ":" in text:
        raise UnsupportedURLError("Geçersiz klasör yolu.")

    raw_segments = [seg.strip() for seg in text.split("/") if seg.strip()]
    if not raw_segments:
        return None
    if len(raw_segments) > 8:
        raise UnsupportedURLError("Klasör yolu en fazla 8 alt klasör derinliğinde olabilir.")

    cleaned_segments: list[str] = []
    for seg in raw_segments:
        if seg in {".", ".."}:
            raise UnsupportedURLError("Geçersiz klasör yolu: '.' veya '..' kullanılamaz.")
        cleaned = sanitize_filename_part(seg, max_len=50, fallback="")
        if not cleaned:
            raise UnsupportedURLError(f"Geçersiz klasör adı: {seg}")
        cleaned_segments.append(cleaned)

    return "/".join(cleaned_segments)


def sanitize_filename_part(value: str | None, max_len: int = 40, fallback: str = "unknown") -> str:
    """Convert text into an ASCII, Samba/iOS-safe filename component."""
    if not value:
        return fallback

    normalized = unicodedata.normalize("NFKD", str(value))
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_only)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    if not cleaned:
        return fallback

    cleaned = cleaned[:max_len].strip("._-")
    if not cleaned or cleaned.upper() in _RESERVED_SMB_NAMES:
        return fallback

    return cleaned


def title_filename(title: str | None, extension: str) -> str | None:
    """File name made from a video title; same rules as the browser extension's saveName."""
    spaced = " ".join(re.sub(r'[\\/:*?"<>|~]', " ", title or "").split())
    printable = "".join(char for char in spaced if not unicodedata.category(char).startswith("C"))
    stem = printable.strip(". ")[:120].strip(". ")
    if not stem:
        return None
    if stem.split(".")[0].upper() in _RESERVED_SMB_NAMES:
        stem = f"_{stem}"
    return f"{stem}{extension}"


def format_media_date(
    upload_date: str | None = None,
    timestamp: int | float | None = None,
    date_obj: datetime | None = None,
) -> str:
    """Format yt-dlp upload_date, timestamp, or datetime (handling falsy dt.NONE) into 'YYYY-MM-DD'."""
    if upload_date and len(upload_date) == 8 and upload_date.isdigit():
        return f"{upload_date[0:4]}-{upload_date[4:6]}-{upload_date[6:8]}"

    # gallery-dl uses dt.NONE (NullDatetime(1, 1, 1)), which is isinstance(datetime) yet falsy.
    if isinstance(date_obj, datetime) and date_obj:
        return date_obj.strftime("%Y-%m-%d")

    if timestamp is not None:
        try:
            dt = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
            return dt.strftime("%Y-%m-%d")
        except (TypeError, ValueError, OSError, OverflowError):
            pass

    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def build_output_filename(
    *,
    upload_date: str | None = None,
    timestamp: int | float | None = None,
    date_obj: datetime | None = None,
    author: str | None,
    media_id: str | int | None,
    index: int | None = None,
    total: int = 1,
    extension: str = "mp4",
) -> str:
    """Build a clean, unique Samba-safe filename."""
    date_part = format_media_date(upload_date=upload_date, timestamp=timestamp, date_obj=date_obj)
    author_part = sanitize_filename_part(author, max_len=36, fallback="unknown")
    id_part = sanitize_filename_part(
        str(media_id) if media_id is not None else None,
        max_len=32,
        fallback="media",
    )
    ext_part = sanitize_filename_part(extension.lstrip(".").lower(), max_len=10, fallback="mp4")

    if total > 1 and index is not None:
        return f"{date_part}_{author_part}_{id_part}_{index}.{ext_part}"
    return f"{date_part}_{author_part}_{id_part}.{ext_part}"
