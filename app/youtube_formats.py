"""What to save from a YouTube video: the video, its sound, its subtitles or its cover."""

from __future__ import annotations

import re
from typing import Any

VIDEO = "video"
KINDS = (VIDEO, "mp3", "subtitles", "thumbnail")
_KNOWN = re.compile(r"video|thumbnail|mp3:(?:128|192|320)|subtitles:[a-z]{2,3}(?:-[A-Za-z]{2,4})?")


def parse_format(value: str | None) -> str:
    """The format as it is stored: "video", "mp3:192", "subtitles:tr" or "thumbnail"."""
    if value is None:
        return VIDEO
    text = "mp3:192" if value == "mp3" else value
    if not _KNOWN.fullmatch(text):
        raise ValueError(f"Bilinmeyen indirme türü: {value[:40]}")
    return text


def subtitle_language(media_format: str) -> str | None:
    kind, _, language = media_format.partition(":")
    return language if kind == "subtitles" else None


def name_mark(media_format: str) -> str:
    """What a file name carries after the title; same as the browser extension's saveName."""
    if media_format == "thumbnail":
        return " - kapak"
    language = subtitle_language(media_format)
    return f".{language}" if language else ""


def pick_subtitle(info: dict[str, Any], language: str) -> str | None:
    """The best subtitle track of a language: written by people, then recognised, then translated."""

    def of_language(tracks: dict[str, Any] | None) -> list[str]:
        return [key for key in tracks or {} if key == language or key.startswith(f"{language}-")]

    written = of_language(info.get("subtitles"))
    automatic = of_language(info.get("automatic_captions"))
    # "en-orig" is what was recognised in the video; "tr-en" would be a translation of a translation.
    order = [
        *sorted(written, key=len),
        *(key for key in automatic if key == f"{language}-orig"),
        *(key for key in automatic if key == language),
    ]
    return order[0] if order else None


def written_languages(info: dict[str, Any]) -> list[str]:
    return sorted(key for key in info.get("subtitles") or {} if key != "live_chat")
