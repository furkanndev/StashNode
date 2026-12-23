"""Hybrid media downloader (yt-dlp + gallery-dl) with iOS/Samba compatibility."""

from __future__ import annotations

import html
import http.cookiejar
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import gallery_dl.cache
import gallery_dl.config
import gallery_dl.extractor
import gallery_dl.extractor.common
import gallery_dl.job
import gallery_dl.util
import yt_dlp

from app.config import Settings
from app.cookie_files import _COOKIE_CANDIDATES, WorkingCopy, find_cookie_file
from app.url_utils import (
    MediaKind,
    UnsupportedURLError,
    build_output_filename,
    parse_and_normalize_url,
)
from app.youtube_formats import VIDEO, pick_subtitle, written_languages

logger = logging.getLogger("stashnode.downloader")

_VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".jfif", ".heic", ".avif"}
_MEDIA_EXTENSIONS = _VIDEO_EXTENSIONS | _IMAGE_EXTENSIONS

# 4K does not fit the container's memory, and long videos would block the queue.
_YOUTUBE_MAX_HEIGHT = 1080

_ALLOWED_GDL_EXTRACTORS: set[tuple[str, str]] = {
    ("instagram", "post"),
    ("instagram", "reel"),
    ("instagram", "stories"),
    ("instagram", "highlights"),
    ("twitter", "tweet"),
    ("tiktok", "post"),
    # Yalnızca tek fotoğraf; "set" tüm albümü indireceği için bilerek yok.
    ("facebook", "photo"),
}

_GALLERY_DL_LOCK = threading.Lock()
_LAST_COOKIE_STATE: dict[str, tuple[str, int] | None] = {}


class MediaDownloadError(RuntimeError):
    """Raised when downloading or preparing media fails."""


@dataclass(frozen=True)
class DownloadResult:
    """Metadata and relative Samba file paths produced by a download job."""

    relative_paths: list[str]
    title: str | None
    author: str | None


@dataclass(frozen=True)
class StreamInfo:
    """Video and audio codec details extracted via ffprobe."""

    video_codec: str | None
    video_pix_fmt: str | None
    audio_codec: str | None


@dataclass(frozen=True)
class _CollectedItem:
    """Intermediate downloaded item before iOS compatibility processing."""

    path: Path
    author: str | None
    title: str | None
    media_id: str | None
    upload_date: str | None
    timestamp: int | float | None
    date_obj: datetime | None
    animated_gif: bool = False


class _YtDlpLogger:
    """Bridge yt-dlp log messages into Python logging."""

    def debug(self, msg: str) -> None:
        if msg.startswith("[debug] "):
            logger.debug(msg)

    def warning(self, msg: str) -> None:
        logger.warning("yt-dlp: %s", msg)

    def error(self, msg: str) -> None:
        logger.error("yt-dlp: %s", msg)


class _ScopedLogCapture(logging.Handler):
    """Capture warning/error messages emitted by gallery-dl during a single job."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage().strip()
        except Exception:
            msg = str(record.msg)
        if msg:
            self.messages.append(msg)


class _StashDownloadJob(gallery_dl.job.DownloadJob):
    """DownloadJob subclass that reliably captures downloaded paths and metadata."""

    def __init__(self, extr: Any, collected: list[tuple[Path, dict[str, Any]]]) -> None:
        super().__init__(extr)
        self._collected = collected

    def initialize(self, kwdict: dict[str, Any] | None = None) -> None:
        super().initialize(kwdict)
        if not isinstance(self.hooks, dict):
            self.hooks = defaultdict(list)
        self.register_hooks({"after": self._record_file})

    def _record_file(self, pathfmt: Any) -> None:
        if pathfmt and getattr(pathfmt, "path", None):
            self._collected.append((Path(pathfmt.path), dict(pathfmt.kwdict)))


def get_cookie_status(cookies_dir: Path) -> dict[str, bool]:
    """Report whether cookie files are present for each supported platform."""
    return {
        platform: find_cookie_file(platform, cookies_dir) is not None
        for platform in _COOKIE_CANDIDATES
    }


def _build_format_selector(max_height: int) -> str:
    if max_height > 0:
        h = max_height
        return (
            f"bv*[height<={h}][vcodec^=avc1][ext=mp4]+ba*[acodec^=mp4a]/"
            f"bv*[height<={h}][vcodec^=avc]+ba*[acodec^=mp4a]/"
            f"bv*[height<={h}]+ba*/b[height<={h}]/bv*+ba/b"
        )
    return (
        "bv*[vcodec^=avc1][ext=mp4]+ba*[acodec^=mp4a]/"
        "bv*[vcodec^=avc]+ba*[acodec^=mp4a]/"
        "bv*+ba/b"
    )


def _youtube_options(max_height: int) -> dict[str, Any]:
    height = min(max_height or _YOUTUBE_MAX_HEIGHT, _YOUTUBE_MAX_HEIGHT)
    return {
        # Sort instead of filtering by height: "res" is the shorter side, which also suits Shorts.
        "format": "bv*+ba/b",
        "format_sort": [f"res:{height}", "vcodec:h264", "acodec:aac"],
        "noplaylist": True,
        "match_filter": yt_dlp.utils.match_filter_func("!is_live"),
    }


_AUTH_ERROR_TOKENS: tuple[str, ...] = (
    "login required",
    "logged out",  # Instagram: "Unauthorized logged out query." (story or highlight without a session)
    "unauthorized",
    "sign in",
    "cookies",
    "requested content is not available",
    "http redirect to login",
    "redirect to challenge",
    "account credentials required",
    "insufficient privileges",
    "protected",
    "rate-limit",
    "429",
    "401",
    "403",
    "nsfw",
    "age-restricted",
)


def looks_like_auth_error(raw_error: str) -> bool:
    """True when the platform refused access or wants a session (login, block, rate limit)."""
    lowered = raw_error.lower()
    return any(token in lowered for token in _AUTH_ERROR_TOKENS)


def _friendly_download_error(platform: str, raw_error: str, *, force_auth: bool = False) -> str:
    lowered = raw_error.lower()
    if force_auth or looks_like_auth_error(raw_error):
        cookie_name = {
            "instagram": "instagram.txt",
            "x": "x.txt",
            "tiktok": "tiktok.txt",
            "facebook": "facebook.txt",
        }.get(platform, f"{platform}.txt")
        return (
            f"Platform erişimi engelledi veya oturum istiyor. "
            f"`config/cookies/{cookie_name}` dosyasını eklemeyi/yenilemeyi deneyin. "
            f"(Detay: {raw_error})"
        )
    if "requested story could not be found" in lowered:
        return f"İstenen hikaye bulunamadı (süresi dolmuş veya silinmiş olabilir). (Detay: {raw_error})"
    if "requested user could not be found" in lowered:
        return f"İstenen kullanıcı bulunamadı. (Detay: {raw_error})"
    if any(token in lowered for token in ("no video", "no formats found", "unable to extract")):
        return f"Bu paylaşımda indirilebilir medya bulunamadı. (Detay: {raw_error})"
    return raw_error


def _is_no_video_error(raw_error: str) -> bool:
    lowered = raw_error.lower()
    return any(
        token in lowered
        for token in ("no video in this post", "no video could be found", "no video formats found")
    )


def _extract_author(entry: dict[str, Any], root_info: dict[str, Any] | None = None) -> str | None:
    sources = (entry, root_info) if root_info is not None else (entry,)
    for source in sources:
        author_val = source.get("author")
        if isinstance(author_val, dict):
            # "uniqueId": TikTok'un kullanıcı adı (gallery-dl).
            for key in ("uniqueId", "name", "nick", "username"):
                val = author_val.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip().lstrip("@")
        elif isinstance(author_val, str) and author_val.strip():
            return author_val.strip().lstrip("@")

        for key in ("username", "uploader_id", "channel_id", "channel", "uploader"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip().lstrip("@")
    return None


def _extract_title(entry: dict[str, Any], root_info: dict[str, Any] | None = None) -> str | None:
    sources = (entry, root_info) if root_info is not None else (entry,)
    for source in sources:
        for key in ("title", "description", "content"):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                single_line = " ".join(value.split())
                return single_line[:200]
    return None


def _extract_media_id(
    entry: dict[str, Any],
    root_info: dict[str, Any] | None = None,
    *,
    prefer_shortcode: bool = False,
) -> str | None:
    keys = (
        ("post_shortcode", "shortcode", "media_id", "tweet_id", "id")
        if prefer_shortcode
        else ("media_id", "post_shortcode", "shortcode", "tweet_id", "id")
    )
    sources = (entry, root_info) if root_info is not None else (entry,)
    for source in sources:
        for key in keys:
            val = source.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
    return None


def _youtube_extra_options(media_format: str) -> dict[str, Any]:
    """yt-dlp options that save something other than the video."""
    kind, _, detail = media_format.partition(":")
    if kind == "mp3":
        return {
            "format": "ba/b",
            "format_sort": [],
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": detail},
                {"key": "FFmpegMetadata"},
            ],
        }
    only = {"skip_download": True, "ignore_no_formats_error": True}
    if kind == "thumbnail":
        return {**only, "writethumbnail": True}
    return {
        **only,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitlesformat": "srt/vtt/best",
        "postprocessors": [{"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"}],
    }


def _extract_subtitles(ydl: Any, url: str, language: str) -> Any:
    """Read the video's page once, choose one track of the language and save it."""
    info = ydl.extract_info(url, download=False, process=False)
    if not isinstance(info, dict):
        return info
    track = pick_subtitle(info, language)
    if track is None:
        others = ", ".join(written_languages(info))
        raise MediaDownloadError(
            f"Bu videoda seçilen dilde ({language}) altyazı yok." + (f" Olanlar: {others}" if others else "")
        )
    ydl.params["subtitleslangs"] = [re.escape(track)]
    return ydl.process_ie_result(info, download=True)


def _collect_ytdlp_entries(
    info: dict[str, Any], job_tmp_dir: Path, extensions: set[str] = _VIDEO_EXTENSIONS
) -> list[_CollectedItem]:
    """Collect downloaded items from yt-dlp extraction info."""
    if isinstance(info.get("entries"), list):
        raw_entries = [entry for entry in info["entries"] if isinstance(entry, dict)]
    else:
        raw_entries = [info]

    collected: list[_CollectedItem] = []
    seen_paths: set[Path] = set()

    for entry in raw_entries:
        candidate_paths: list[Path] = []
        requested = entry.get("requested_downloads")
        if isinstance(requested, list):
            for dl in requested:
                if isinstance(dl, dict) and dl.get("filepath"):
                    candidate_paths.append(Path(dl["filepath"]))

        if not candidate_paths and entry.get("_filename"):
            candidate_paths.append(Path(entry["_filename"]))

        for path in candidate_paths:
            if path.is_file() and path.suffix.lower() in extensions and path not in seen_paths:
                seen_paths.add(path)
                collected.append(
                    _CollectedItem(
                        path=path,
                        author=_extract_author(entry, info),
                        title=_extract_title(entry, info),
                        media_id=_extract_media_id(entry, info, prefer_shortcode=True),
                        upload_date=entry.get("upload_date") or info.get("upload_date"),
                        timestamp=entry.get("timestamp") or info.get("timestamp"),
                        date_obj=None,
                        # X, "GIF" paylaşımlarını /tweet_video/ altında sessiz MP4 olarak sunar.
                        animated_gif="video.twimg.com/tweet_video/" in str(entry.get("url") or ""),
                    )
                )

    if not collected and job_tmp_dir.is_dir():
        disk_files = sorted(
            p
            for p in job_tmp_dir.iterdir()
            if p.is_file() and p.suffix.lower() in extensions and not p.name.startswith(".")
        )
        for path in disk_files:
            collected.append(
                _CollectedItem(
                    path=path,
                    author=_extract_author(info),
                    title=_extract_title(info),
                    media_id=_extract_media_id(info, prefer_shortcode=True),
                    upload_date=info.get("upload_date"),
                    timestamp=info.get("timestamp"),
                    date_obj=None,
                )
            )

    return collected


def _probe_streams(file_path: Path) -> StreamInfo:
    """Inspect video/audio codecs with ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,pix_fmt",
        "-of",
        "json",
        str(file_path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError as exc:
        raise MediaDownloadError("ffprobe bulunamadı; container içinde ffmpeg kurulu olmalıdır.") from exc
    except subprocess.CalledProcessError as exc:
        raise MediaDownloadError(f"Video akışı incelenemedi: {exc.stderr.strip()}") from exc

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaDownloadError("ffprobe çıktısı çözümlenemedi.") from exc

    video_codec: str | None = None
    video_pix_fmt: str | None = None
    audio_codec: str | None = None

    for stream in payload.get("streams", []):
        stype = stream.get("codec_type")
        if stype == "video" and video_codec is None:
            video_codec = stream.get("codec_name")
            video_pix_fmt = stream.get("pix_fmt")
        elif stype == "audio" and audio_codec is None:
            audio_codec = stream.get("codec_name")

    return StreamInfo(
        video_codec=video_codec,
        video_pix_fmt=video_pix_fmt,
        audio_codec=audio_codec,
    )


def _prepare_ios_mp4(src_path: Path, dst_path: Path, transcode_if_needed: bool) -> None:
    """Ensure the output MP4 plays cleanly on iOS over Samba (H.264 + AAC + faststart)."""
    streams = _probe_streams(src_path)
    if not streams.video_codec:
        raise MediaDownloadError("İndirilen dosyada geçerli bir video akışı bulunamadı.")

    is_h264_yuv420 = streams.video_codec == "h264" and streams.video_pix_fmt in {
        None,
        "",
        "yuv420p",
        "yuvj420p",
    }
    is_aac_or_silent = streams.audio_codec is None or streams.audio_codec == "aac"

    cmd: list[str] = ["ffmpeg", "-y", "-i", str(src_path)]

    if is_h264_yuv420 and is_aac_or_silent:
        cmd.extend(["-c", "copy"])
    elif not transcode_if_needed:
        cmd.extend(["-c", "copy"])
    elif is_h264_yuv420:
        cmd.extend(["-c:v", "copy"])
        if streams.audio_codec is not None:
            cmd.extend(["-c:a", "aac", "-b:a", "128k"])
    else:
        cmd.extend(
            [
                "-threads",
                "2",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "22",
                "-pix_fmt",
                "yuv420p",
            ]
        )
        if streams.audio_codec is not None:
            cmd.extend(["-c:a", "aac", "-b:a", "128k"])

    cmd.extend(["-movflags", "+faststart", str(dst_path)])

    try:
        subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError as exc:
        raise MediaDownloadError("ffmpeg bulunamadı; container içinde ffmpeg kurulu olmalıdır.") from exc
    except subprocess.CalledProcessError as exc:
        raise MediaDownloadError(f"Video iOS uyumlu formata hazırlanamadı: {exc.stderr.strip()}") from exc


def _convert_image_to_jpg(src_path: Path, dst_path: Path) -> bool:
    """Convert .webp/.avif images to iOS-friendly JPEG; return False if conversion fails."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src_path),
        "-frames:v",
        "1",
        "-pix_fmt",
        "yuvj420p",
        "-q:v",
        "2",
        str(dst_path),
    ]
    try:
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        return dst_path.is_file() and dst_path.stat().st_size > 0
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        logger.warning("Could not convert %s to jpg (%s); keeping original format.", src_path.name, exc)
        dst_path.unlink(missing_ok=True)
        return False


def _convert_video_to_gif(src_path: Path, dst_path: Path) -> bool:
    """Convert a silent MP4 into a looping GIF; return False if conversion fails."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src_path),
        "-filter_complex",
        # Videoya özel 256 renklik palet, ffmpeg'in sabit varsayılan paletinden çok daha temiz sonuç verir.
        "[0:v]split[a][b];[a]palettegen=stats_mode=diff[p];"
        "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
        "-loop",
        "0",
        str(dst_path),
    ]
    try:
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        return dst_path.is_file() and dst_path.stat().st_size > 0
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", None) or exc
        logger.warning("Could not convert %s to gif (%s); keeping mp4.", src_path.name, detail)
        dst_path.unlink(missing_ok=True)
        return False


def _prepare_media_file(
    src_path: Path,
    dst_base: Path,
    transcode_if_needed: bool,
    animated_gif: bool = False,
) -> Path:
    """Prepare a video (H.264/AAC MP4), a GIF, or an iOS-compatible image in dst_base."""
    ext = src_path.suffix.lower()
    if animated_gif and ext in _VIDEO_EXTENSIONS:
        out_gif = dst_base.with_suffix(".gif")
        if _convert_video_to_gif(src_path, out_gif):
            return out_gif
    if ext in _VIDEO_EXTENSIONS:
        out_mp4 = dst_base.with_suffix(".mp4")
        _prepare_ios_mp4(src_path, out_mp4, transcode_if_needed=transcode_if_needed)
        return out_mp4

    if ext in {".jpg", ".jpeg"}:
        out_jpg = dst_base.with_suffix(".jpg")
        shutil.copyfile(src_path, out_jpg)
        return out_jpg

    if ext == ".jfif":
        with open(src_path, "rb") as fh:
            magic = fh.read(3)
        out_jpg = dst_base.with_suffix(".jpg")
        if magic == b"\xff\xd8\xff":
            shutil.copyfile(src_path, out_jpg)
            return out_jpg
        if _convert_image_to_jpg(src_path, out_jpg):
            return out_jpg
        fallback_path = dst_base.with_suffix(ext)
        shutil.copyfile(src_path, fallback_path)
        return fallback_path

    if ext in {".webp", ".avif"}:
        out_jpg = dst_base.with_suffix(".jpg")
        if _convert_image_to_jpg(src_path, out_jpg):
            return out_jpg
        fallback_path = dst_base.with_suffix(ext)
        shutil.copyfile(src_path, fallback_path)
        return fallback_path

    if ext in {".png", ".gif", ".heic"}:
        out_img = dst_base.with_suffix(ext)
        shutil.copyfile(src_path, out_img)
        return out_img

    if ext in {".mp3", ".srt"}:
        out = dst_base.with_suffix(ext)
        shutil.copyfile(src_path, out)
        return out

    raise MediaDownloadError(f"Desteklenmeyen dosya türü: {ext}")


def _is_disk_root(folder: str) -> bool:
    """True for the mount points of extra disks: 'Depo' or 'Diskler/<name>'."""
    parts = folder.split("/")
    return parts == ["Depo"] or (len(parts) == 2 and parts[0] == "Diskler")


def output_folder(target_folder: str | None, platform: str, media_kind: str) -> str:
    """Folder (relative to downloads) a job's files go to."""
    layout = "instagram/stories" if platform == "instagram" and media_kind == "story" else platform
    if not target_folder:
        return layout
    return f"{target_folder}/{layout}" if _is_disk_root(target_folder) else target_folder


_COPY_CHUNK = 16 * 1024 * 1024


def _sync_to_disk(fd: int) -> None:
    getattr(os, "fdatasync", os.fsync)(fd)


def _atomic_install(prepared_path: Path, target_path: Path) -> None:
    """Copy into hidden temp file inside target_dir and atomically rename into place."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    hidden_tmp = target_path.parent / f".{target_path.name}.part"
    try:
        # Pages not yet on disk count against the container's memory limit, and a large video
        # piling them up gets the server killed. Write them out as we go.
        with open(prepared_path, "rb+") as source, open(hidden_tmp, "wb") as target:
            _sync_to_disk(source.fileno())
            while chunk := source.read(_COPY_CHUNK):
                target.write(chunk)
                target.flush()
                _sync_to_disk(target.fileno())
        os.replace(hidden_tmp, target_path)
    except Exception:
        if hidden_tmp.exists():
            hidden_tmp.unlink(missing_ok=True)
        raise


def _unwrap_login_next(url: str, root: str) -> str:
    """Return the page a login redirect was heading to."""
    split = urlsplit(url)
    if "/accounts/login" in split.path or split.path.startswith("/login"):
        next_param = parse_qs(split.query).get("next", [None])[0]
        if next_param:
            decoded = unquote(next_param)
            if decoded.startswith("/"):
                return f"{root}{decoded}"
            if decoded.startswith(("http://", "https://")):
                return decoded
    return url


def _resolve_share_url_if_needed(
    canonical_url: str,
    platform: str,
    cookies_dir: Path | None = None,
) -> tuple[str, MediaKind | None]:
    """Resolve Instagram and Facebook share redirect links to their canonical URL."""
    split = urlsplit(canonical_url)
    is_share = "/share/" in split.path or split.hostname == "fb.watch"
    if platform not in {"instagram", "facebook"} or not is_share:
        return canonical_url, None

    handlers: list[Any] = []
    if cookies_dir is not None:
        cookie_file = find_cookie_file(platform, cookies_dir)
        if cookie_file is not None:
            jar = http.cookiejar.MozillaCookieJar()
            try:
                jar.load(str(cookie_file), ignore_discard=True, ignore_expires=True)
                handlers.append(urllib.request.HTTPCookieProcessor(jar))
            except Exception as exc:
                # Not the error itself: it quotes the cookie line it stopped at.
                logger.debug("Ignoring unreadable cookie file during share resolve: %s", type(exc).__name__)

    # Facebook, iPhone kimliğine yönlendirme yerine mobil paylaşım sayfasını döndürür.
    user_agent = (
        "StashNode/1.0"
        if platform == "facebook"
        else "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"
    )
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        canonical_url,
        headers={
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml",
        },
        method="GET",
    )
    try:
        with opener.open(req, timeout=10) as resp:
            final_url = _unwrap_login_next(resp.geturl(), f"https://www.{platform}.com")
        parsed = parse_and_normalize_url(final_url)
        if parsed.platform == platform and parsed.media_kind != "share":
            logger.info("Resolved share URL %s -> %s", canonical_url, parsed.canonical_url)
            return parsed.canonical_url, parsed.media_kind
    except (urllib.error.URLError, OSError, ValueError, UnsupportedURLError) as exc:
        logger.debug("Could not pre-resolve share URL %s: %s", canonical_url, exc)

    return canonical_url, None


def _invalidate_gdl_memory_cache_if_needed(platform: str, cookie_file: Path | None) -> None:
    """Clear gallery-dl in-memory cache on cookie change or if cache grows too large."""
    new_state: tuple[str, int] | None = None
    if cookie_file is not None and cookie_file.is_file():
        new_state = (str(cookie_file), cookie_file.stat().st_mtime_ns)

    prev_state = _LAST_COOKIE_STATE.get(platform)
    cache_mem = getattr(gallery_dl.extractor.common, "CACHE_MEMORY", None)
    if prev_state != new_state:
        _LAST_COOKIE_STATE[platform] = new_state
        if isinstance(cache_mem, dict):
            cache_mem.clear()
        gdl_module = "twitter" if platform == "x" else platform
        gallery_dl.cache.clear(gdl_module)
    elif isinstance(cache_mem, dict) and len(cache_mem) > 256:
        cache_mem.clear()


class JobStopped(Exception):
    """The download was paused or cancelled; its partial files are still there."""


class _Interrupt(BaseException):
    """Raised from the progress hook. Not an Exception, so neither yt-dlp's error handling nor
    the fallbacks to another downloader catch it."""


def _progress_after(event: dict[str, Any], previous: int | None) -> int | None:
    """Percent of the whole download after a yt-dlp progress event; None when there is none.

    Video and audio come as two files, so the video fills up to 90 and the audio the rest.
    """
    info = event.get("info_dict") or {}
    video_only = info.get("acodec") == "none"
    audio_only = info.get("vcodec") == "none"
    if event.get("status") != "downloading":
        return previous if video_only else None

    total = event.get("total_bytes") or event.get("total_bytes_estimate")
    if not total:
        return previous
    part = min((event.get("downloaded_bytes") or 0) / total, 1.0)
    start, span = (90, 10) if audio_only else (0, 90 if video_only else 100)
    return max(previous or 0, int(start + span * part))


class VideoDownloader:
    """Downloads videos, photos, carousels, and stories into Samba directories."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.progress: dict[int, int] = {}  # job id -> percent, while its media is coming in
        self._job_id: int | None = None  # the worker runs one job at a time
        self._stops: set[int] = set()

    def request_stop(self, job_id: int) -> None:
        """Ask the running download to stop. It can only do so while media is coming in."""
        self._stops.add(job_id)

    def allow(self, job_id: int) -> None:
        self._stops.discard(job_id)

    def discard(self, job_id: int) -> None:
        """Forget a stopped job and delete its partial files."""
        self.allow(job_id)
        self.progress.pop(job_id, None)
        shutil.rmtree(self.settings.tmp_dir / f"job_{job_id}", ignore_errors=True)

    def _note_progress(self, event: dict[str, Any]) -> None:
        if self._job_id in self._stops:
            raise _Interrupt()
        # A hook that raises aborts the download, so a surprising event is only logged.
        try:
            if self._job_id is None:
                return
            percent = _progress_after(event, self.progress.get(self._job_id))
            if percent is None:
                self.progress.pop(self._job_id, None)
            else:
                self.progress[self._job_id] = percent
        except Exception:
            logger.debug("Could not read download progress", exc_info=True)

    def _download_with_yt_dlp(
        self,
        target_url: str,
        platform: str,
        job_tmp_dir: Path,
        cookie_file: Path | None,
        media_format: str = VIDEO,
    ) -> list[_CollectedItem]:
        yt_dir = job_tmp_dir / "ytdlp"
        yt_dir.mkdir(parents=True, exist_ok=True)
        ydl_opts: dict[str, Any] = {
            "outtmpl": str(yt_dir / "%(autonumber)03d_%(id)s.%(ext)s"),
            "format": _build_format_selector(self.settings.max_video_height),
            "merge_output_format": "mp4",
            "noplaylist": False,
            "quiet": True,
            "no_warnings": False,
            "socket_timeout": 30,
            "retries": 3,
            "fragment_retries": 3,
            "restrictfilenames": True,
            "logger": _YtDlpLogger(),
            "progress_hooks": [self._note_progress],
        }
        cookies: WorkingCopy | None = None
        if cookie_file is not None:
            cookies = WorkingCopy(platform, cookie_file, job_tmp_dir / cookie_file.name)
            ydl_opts["cookiefile"] = str(cookies.path)
        if platform == "youtube":
            ydl_opts.update(_youtube_options(self.settings.max_video_height))
        kind, _, detail = media_format.partition(":")
        if media_format != VIDEO:
            ydl_opts.update(_youtube_extra_options(media_format))

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                if kind == "subtitles":
                    info = _extract_subtitles(ydl, target_url, detail)
                else:
                    info = ydl.extract_info(target_url, download=True)
        except yt_dlp.utils.DownloadError as exc:
            if kind == "subtitles" and "429" in str(exc):
                raise MediaDownloadError(
                    "YouTube altyazı isteklerini şu an sınırlıyor; biraz sonra yeniden deneyin."
                ) from exc
            raise MediaDownloadError(_friendly_download_error(platform, str(exc))) from exc
        except MediaDownloadError:
            raise
        except Exception as exc:
            raise MediaDownloadError(f"İndirme sırasında beklenmeyen hata: {exc}") from exc
        finally:
            if cookies is not None:
                cookies.give_back()

        if not isinstance(info, dict):
            raise MediaDownloadError("Medya bilgisi alınamadı.")

        if platform in {"facebook", "tiktok"}:
            # Kimlik alanları anlamsız sayılar; dosya adında "uploader" (sayfa veya kullanıcı adı) görünsün.
            for entry in (info, *(info.get("entries") or [])):
                if isinstance(entry, dict) and entry.get("uploader"):
                    for key in ("uploader_id", "channel_id", "channel"):
                        entry.pop(key, None)

        extensions = {"mp3": {".mp3"}, "subtitles": {".srt"}, "thumbnail": _IMAGE_EXTENSIONS}.get(kind, _VIDEO_EXTENSIONS)
        items = _collect_ytdlp_entries(info, yt_dir, extensions)
        if kind == "subtitles":  # two languages of one video must not share a file name
            items = [replace(item, media_id=f"{item.media_id}_{detail}") for item in items[:1]]
        if not items:
            raise MediaDownloadError("Bu paylaşımda indirilebilir medya bulunamadı.")
        return items

    def _download_instagram_embed_fallback(
        self,
        target_url: str,
        job_tmp_dir: Path,
    ) -> list[_CollectedItem]:
        """Extract public Instagram post/carousel images and videos without cookies via embed."""
        parts = [seg for seg in urlsplit(target_url).path.split("/") if seg]
        shortcode: str | None = None
        for idx, seg in enumerate(parts):
            if seg in {"p", "reel", "reels", "tv"} and idx + 1 < len(parts):
                shortcode = parts[idx + 1]
                break
        if not shortcode:
            raise MediaDownloadError("Instagram gönderi kodu çözümlenemedi.")

        embed_url = f"https://www.instagram.com/p/{shortcode}/embed/captioned/"
        req = urllib.request.Request(
            embed_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = resp.read().decode("utf-8", "ignore")
        except (urllib.error.URLError, OSError) as exc:
            raise MediaDownloadError(f"Instagram gönderisi alınamadı: {exc}") from exc

        marker = '"contextJSON":'
        pos = body.find(marker)
        media: dict[str, Any] | None = None
        if pos != -1:
            try:
                raw_str, _ = json.JSONDecoder().raw_decode(body, pos + len(marker))
                if isinstance(raw_str, str):
                    ctx = json.loads(raw_str)
                    candidate = (ctx.get("gql_data") or {}).get("shortcode_media")
                    if isinstance(candidate, dict) and candidate:
                        media = candidate
            except Exception as exc:
                logger.debug("Could not parse contextJSON for %s: %s", shortcode, exc)

        author: str | None = None
        title: str | None = None
        timestamp: int | float | None = None
        nodes: list[dict[str, Any]] = []

        if media is not None:
            owner = media.get("owner")
            if isinstance(owner, dict) and isinstance(owner.get("username"), str):
                author = owner["username"].strip().lstrip("@")

            cap_edges = (media.get("edge_media_to_caption") or {}).get("edges") or []
            if cap_edges and isinstance(cap_edges[0], dict):
                text = ((cap_edges[0].get("node") or {}).get("text") or "").strip()
                if text:
                    title = " ".join(text.split())[:200]

            timestamp = media.get("taken_at_timestamp")
            sidecar_edges = (media.get("edge_sidecar_to_children") or {}).get("edges") or []
            nodes = [
                e["node"]
                for e in sidecar_edges
                if isinstance(e, dict) and isinstance(e.get("node"), dict)
            ] or [media]
        else:
            img_tag = re.search(r'<img\b[^>]*class="[^"]*\bEmbeddedMediaImage\b[^"]*"[^>]*>', body)
            if img_tag:
                src_match = re.search(r'src="([^"]+)"', img_tag.group(0))
                if src_match:
                    img_url = html.unescape(src_match.group(1))
                    nodes = [{"id": shortcode, "is_video": False, "display_url": img_url}]

            user_match = re.search(r'class="[^"]*\bUsernameText\b[^"]*"[^>]*>([^<]+)<', body)
            if user_match:
                author = user_match.group(1).strip().lstrip("@")

        if not nodes:
            raise MediaDownloadError(
                _friendly_download_error(
                    "instagram",
                    "Gönderi içeriği oturum olmadan açılamadı (gizli hesap olabilir)",
                    force_auth=True,
                )
            )

        embed_dir = job_tmp_dir / "embed"
        embed_dir.mkdir(parents=True, exist_ok=True)
        collected: list[_CollectedItem] = []

        for idx, node in enumerate(nodes, start=1):
            is_video = bool(node.get("is_video"))
            media_url = node.get("video_url") if is_video else None
            if not media_url:
                media_url = node.get("display_url")
            if not media_url:
                continue

            url_ext = Path(urlsplit(media_url).path).suffix.lower()
            if url_ext not in _MEDIA_EXTENSIONS:
                url_ext = ".mp4" if is_video else ".jpg"

            node_id = str(node.get("id") or shortcode) if len(nodes) > 1 else shortcode
            local_file = embed_dir / f"{idx:03d}_{node_id}{url_ext}"
            dl_req = urllib.request.Request(media_url, headers={"User-Agent": "Mozilla/5.0"})
            try:
                with urllib.request.urlopen(dl_req, timeout=20) as mresp, open(local_file, "wb") as out:
                    shutil.copyfileobj(mresp, out)
            except (urllib.error.URLError, OSError) as exc:
                raise MediaDownloadError(f"Medya dosyası indirilemedi: {exc}") from exc

            collected.append(
                _CollectedItem(
                    path=local_file,
                    author=author,
                    title=title,
                    media_id=node_id,
                    upload_date=None,
                    timestamp=timestamp,
                    date_obj=None,
                )
            )

        if not collected:
            raise MediaDownloadError("Bu gönderide indirilebilir medya bulunamadı.")
        return collected

    def _download_with_gallery_dl(
        self,
        target_url: str,
        platform: str,
        job_tmp_dir: Path,
        cookie_file: Path | None,
    ) -> tuple[list[_CollectedItem], int, list[str]]:
        gdl_dir = job_tmp_dir / "gdl"
        gdl_dir.mkdir(parents=True, exist_ok=True)

        raw_collected: list[tuple[Path, dict[str, Any]]] = []
        capture = _ScopedLogCapture()
        watched_loggers = [
            logging.getLogger(name)
            for name in ("instagram", "twitter", "tiktok", "facebook", "download", "ytdl", "postprocessor", "gallery-dl")
        ]

        with _GALLERY_DL_LOCK:
            gallery_dl.util.FLAGS.clear()
            gallery_dl.config.clear()
            gallery_dl.config.set(("cache",), "file", str(self.settings.gallery_dl_cache_path))
            _invalidate_gdl_memory_cache_if_needed(platform, cookie_file)
            gallery_dl.config.set(("output",), "mode", "null")
            gallery_dl.config.set(("extractor",), "base-directory", str(gdl_dir))
            gallery_dl.config.set(("extractor",), "directory", [])
            gallery_dl.config.set(("extractor",), "skip", "enumerate")
            gallery_dl.config.set(("extractor",), "children", False)
            gallery_dl.config.set(("extractor",), "cookies-update", False)
            gallery_dl.config.set(("extractor", "instagram"), "user-cache", False)
            gallery_dl.config.set(("extractor", "instagram"), "videos", "merged")
            gallery_dl.config.set(("downloader", "ytdl"), "module", "yt_dlp")
            gallery_dl.config.set(("downloader", "ytdl"), "forward-cookies", True)
            gallery_dl.config.set(
                ("downloader", "ytdl"),
                "format",
                _build_format_selector(self.settings.max_video_height),
            )
            gallery_dl.config.set(("downloader", "ytdl"), "outtmpl", None)
            if cookie_file is not None:
                gallery_dl.config.set(("extractor",), "cookies", str(cookie_file))

            for log_obj in watched_loggers:
                log_obj.addHandler(capture)

            try:
                extr = gallery_dl.extractor.find(target_url)
                if extr is None or (extr.category, extr.subcategory) not in _ALLOWED_GDL_EXTRACTORS:
                    raise MediaDownloadError("Bu bağlantı türü medya çıkarıcı tarafından desteklenmiyor.")
                job_obj = _StashDownloadJob(extr, raw_collected)
                status = int(job_obj.run() or 0)
            finally:
                for log_obj in watched_loggers:
                    log_obj.removeHandler(capture)
                gallery_dl.util.FLAGS.clear()
                gallery_dl.config.clear()

        items: list[_CollectedItem] = []
        seen_paths: set[Path] = set()
        prefer_shortcode = len(raw_collected) == 1 and platform == "instagram"

        for path, meta in raw_collected:
            if path.is_file() and path.suffix.lower() in _MEDIA_EXTENSIONS and path not in seen_paths:
                seen_paths.add(path)
                items.append(
                    _CollectedItem(
                        path=path,
                        author=_extract_author(meta),
                        title=_extract_title(meta),
                        media_id=_extract_media_id(meta, prefer_shortcode=prefer_shortcode),
                        upload_date=None,
                        timestamp=None,
                        date_obj=meta.get("date"),
                        animated_gif=meta.get("type") == "animated_gif",
                    )
                )

        return items, status, capture.messages

    def _run_gallery_dl_or_raise(
        self,
        *,
        target_url: str,
        platform: str,
        media_kind: MediaKind,
        job_tmp_dir: Path,
        cookie_file: Path | None,
    ) -> list[_CollectedItem]:
        items, status, errors = self._download_with_gallery_dl(
            target_url, platform, job_tmp_dir, cookie_file
        )
        if items:
            return items

        detail = "; ".join(errors[-3:]) if errors else ""
        if status & 24 or any(
            token in detail.lower()
            for token in ("login", "challenge", "credentials", "401", "403", "429", "protected")
        ):
            raise MediaDownloadError(
                _friendly_download_error(
                    platform,
                    detail or f"HTTP/Auth hata kodu: {status}",
                    force_auth=True,
                )
            )

        if media_kind == "story":
            if detail:
                raise MediaDownloadError(_friendly_download_error(platform, detail))
            raise MediaDownloadError("Aktif hikaye bulunamadı (süresi dolmuş veya gizli hesap olabilir).")

        if status != 0:
            raise MediaDownloadError(_friendly_download_error(platform, detail or f"İndirme hatası (kod: {status})"))

        raise MediaDownloadError("Bu paylaşımda indirilebilir medya (fotoğraf/video) bulunamadı.")

    def download(
        self,
        canonical_url: str,
        platform: str,
        job_id: int,
        media_kind: MediaKind | None = None,
        target_folder: str | None = None,
        media_format: str = VIDEO,
    ) -> DownloadResult:
        """Execute hybrid download, ensure iOS/Samba compatibility, and install atomically."""
        job_tmp_dir = self.settings.tmp_dir / f"job_{job_id}"
        job_tmp_dir.mkdir(parents=True, exist_ok=True)
        self._job_id = job_id
        cookie_file = find_cookie_file(platform, self.settings.cookies_dir)
        if cookie_file is not None:
            logger.info("Job %s using cookie file %s", job_id, cookie_file.name)

        target_url, resolved_kind = _resolve_share_url_if_needed(
            canonical_url, platform, self.settings.cookies_dir
        )
        effective_kind = resolved_kind or media_kind
        if effective_kind is None:
            try:
                effective_kind = parse_and_normalize_url(target_url).media_kind
            except UnsupportedURLError:
                effective_kind = "reel"

        stopped = False
        try:
            items: list[_CollectedItem]
            if platform == "youtube":
                extra = {} if media_format == VIDEO else {"media_format": media_format}
                items = self._download_with_yt_dlp(target_url, platform, job_tmp_dir, cookie_file, **extra)
            elif platform == "facebook":
                if effective_kind == "share":
                    raise MediaDownloadError(
                        "Facebook paylaşım bağlantısı çözülemedi. Videoyu açıp adres çubuğundaki "
                        "bağlantıyı gönderin veya `config/cookies/facebook.txt` ekleyin."
                    )
                if effective_kind == "post":
                    items = self._run_gallery_dl_or_raise(
                        target_url=target_url,
                        platform=platform,
                        media_kind="post",
                        job_tmp_dir=job_tmp_dir,
                        cookie_file=cookie_file,
                    )
                else:
                    try:
                        items = self._download_with_yt_dlp(target_url, platform, job_tmp_dir, cookie_file)
                    except MediaDownloadError as exc:
                        if "no video" not in str(exc).lower():
                            raise
                        raise MediaDownloadError(
                            "Bu paylaşımda indirilebilir video bulunamadı. Fotoğrafsa fotoğrafı açıp "
                            "onun bağlantısını gönderin; herkese açık değilse "
                            f"`config/cookies/facebook.txt` ekleyin. (Detay: {exc})"
                        ) from exc
            elif platform == "tiktok":
                if effective_kind == "post":
                    items = self._run_gallery_dl_or_raise(
                        target_url=target_url,
                        platform=platform,
                        media_kind="post",
                        job_tmp_dir=job_tmp_dir,
                        cookie_file=cookie_file,
                    )
                else:
                    try:
                        items = self._download_with_yt_dlp(target_url, platform, job_tmp_dir, cookie_file)
                    except MediaDownloadError:
                        items = self._run_gallery_dl_or_raise(
                            target_url=target_url,
                            platform=platform,
                            media_kind="post",
                            job_tmp_dir=job_tmp_dir,
                            cookie_file=cookie_file,
                        )
            elif effective_kind == "reel":
                try:
                    items = self._download_with_yt_dlp(target_url, platform, job_tmp_dir, cookie_file)
                except MediaDownloadError as ytdlp_err:
                    if not _is_no_video_error(str(ytdlp_err)):
                        raise
                    items = self._run_gallery_dl_or_raise(
                        target_url=target_url,
                        platform=platform,
                        media_kind="post",
                        job_tmp_dir=job_tmp_dir,
                        cookie_file=cookie_file,
                    )
            elif effective_kind == "story":
                items = self._run_gallery_dl_or_raise(
                    target_url=target_url,
                    platform=platform,
                    media_kind="story",
                    job_tmp_dir=job_tmp_dir,
                    cookie_file=cookie_file,
                )
            else:
                if platform == "instagram" and cookie_file is None:
                    try:
                        items = self._download_instagram_embed_fallback(target_url, job_tmp_dir)
                    except MediaDownloadError as embed_err:
                        try:
                            items = self._download_with_yt_dlp(target_url, platform, job_tmp_dir, cookie_file)
                        except MediaDownloadError as ytdlp_err:
                            if _is_no_video_error(str(ytdlp_err)):
                                raise embed_err
                            raise ytdlp_err
                else:
                    try:
                        items = self._run_gallery_dl_or_raise(
                            target_url=target_url,
                            platform=platform,
                            media_kind="post",
                            job_tmp_dir=job_tmp_dir,
                            cookie_file=cookie_file,
                        )
                    except MediaDownloadError as gdl_err:
                        if platform == "instagram":
                            try:
                                items = self._download_instagram_embed_fallback(target_url, job_tmp_dir)
                            except MediaDownloadError:
                                pass
                            else:
                                gdl_err = None  # type: ignore[assignment]
                        if gdl_err is not None:
                            try:
                                items = self._download_with_yt_dlp(target_url, platform, job_tmp_dir, cookie_file)
                            except MediaDownloadError as ytdlp_err:
                                if _is_no_video_error(str(ytdlp_err)):
                                    raise gdl_err
                                raise ytdlp_err

            self.progress.pop(job_id, None)  # preparing the files has no percentage
            rel_prefix = output_folder(target_folder, platform, effective_kind)
            target_dir = self.settings.resolve_download_path(rel_prefix)
            target_dir.mkdir(parents=True, exist_ok=True)

            id_counts = Counter(item.media_id or "media" for item in items)
            id_running_index: dict[str, int] = defaultdict(int)

            relative_paths: list[str] = []
            primary_title: str | None = None
            primary_author: str | None = None

            for seq_idx, item in enumerate(items, start=1):
                if primary_author is None and item.author:
                    primary_author = item.author
                if primary_title is None and item.title:
                    primary_title = item.title

                id_key = item.media_id or "media"
                total_for_id = id_counts[id_key]
                id_running_index[id_key] += 1
                sub_index = id_running_index[id_key] if total_for_id > 1 else None

                prepared_base = job_tmp_dir / f"prepared_{seq_idx}"
                prepared_path = _prepare_media_file(
                    item.path,
                    prepared_base,
                    transcode_if_needed=self.settings.transcode_if_needed,
                    animated_gif=item.animated_gif,
                )
                final_ext = prepared_path.suffix.lstrip(".").lower()

                filename = build_output_filename(
                    upload_date=item.upload_date,
                    timestamp=item.timestamp,
                    date_obj=item.date_obj,
                    author=item.author,
                    media_id=item.media_id,
                    index=sub_index,
                    total=total_for_id,
                    extension=final_ext,
                )
                final_path = target_dir / filename
                _atomic_install(prepared_path, final_path)
                relative_paths.append(f"{rel_prefix}/{filename}")

            return DownloadResult(
                relative_paths=relative_paths,
                title=primary_title,
                author=primary_author,
            )
        except _Interrupt:
            stopped = True
            raise JobStopped() from None
        finally:
            # A stopped job keeps its files and percent, to carry on from there.
            if not stopped:
                self.discard(job_id)
