"""Cookie files uploaded on the web page: checked, cut down to one site, written safely."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from app.downloader import _COOKIE_CANDIDATES, find_cookie_file

_HTTP_ONLY = "#HttpOnly_"
_HEADER = "# Netscape HTTP Cookie File\n"

# platform -> (its domains, the cookies that together mean "signed in")
SITES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "instagram": (("instagram.com",), ("sessionid",)),
    "x": (("x.com", "twitter.com"), ("auth_token",)),
    "tiktok": (("tiktok.com",), ("sessionid",)),
    "facebook": (("facebook.com",), ("c_user", "xs")),
    "youtube": (("youtube.com",), ("LOGIN_INFO",)),
}


class CookieFileError(ValueError):
    """The file cannot be used; the message is shown to the user and never quotes the file."""


@dataclass(frozen=True)
class _Login:
    """What the site's own lines say about the session in them."""

    lines: list[str]
    complete: bool
    expires: float | None  # None: ends with the browser session

    def expired(self, now: float) -> bool:
        return self.expires is not None and self.expires <= now


def _read(platform: str, text: str) -> _Login:
    domains, required = SITES[platform]
    lines: list[str] = []
    found: dict[str, float] = {}  # login cookie -> latest expiry, infinity for a session cookie
    for raw in text.removeprefix("\ufeff").split("\n"):
        line = raw.rstrip("\r")
        fields = line.removeprefix(_HTTP_ONLY).split("\t")
        if len(fields) != 7 or fields[0].startswith("#"):
            continue
        domain = fields[0].lower().lstrip(".")
        if not any(domain == own or domain.endswith("." + own) for own in domains):
            continue
        try:
            expires = float(fields[4] or 0)
        except ValueError:
            continue
        lines.append(line)
        if fields[5] in required and fields[6]:
            found[fields[5]] = max(found.get(fields[5], 0.0), expires if expires > 0 else float("inf"))
    earliest = min(found.values(), default=float("inf"))
    return _Login(lines, all(name in found for name in required), None if earliest == float("inf") else earliest)


def clean_cookie_text(platform: str, text: str, now: float) -> str:
    """The site's own lines only: exporters often write every site's session into one file."""
    login = _read(platform, text)
    if not login.lines:
        raise CookieFileError(f"Dosyada {SITES[platform][0][0]} cookie'si bulunamadı. Netscape biçiminde bir cookies.txt seçin.")
    if not login.complete:
        raise CookieFileError("Dosyada giriş bilgisi yok. Siteye giriş yaptıktan sonra dosyayı yeniden dışa aktarın.")
    if login.expired(now):
        raise CookieFileError("Dosyadaki oturumun süresi dolmuş. Siteye yeniden giriş yapıp dosyayı dışa aktarın.")
    return _HEADER + "\n".join(login.lines) + "\n"


def save_cookie(platform: str, text: str, folder: Path, now: float) -> None:
    """Replace the platform's file in one step; a refused or failed upload leaves the old one."""
    cleaned = clean_cookie_text(platform, text, now)
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".cookie-")  # created readable by its owner only
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
            file.write(cleaned)
        os.replace(tmp, folder / f"{platform}.txt")
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def delete_cookie(platform: str, folder: Path) -> bool:
    deleted = False
    for name in _COOKIE_CANDIDATES[platform]:
        file = folder / name
        if file.is_file():
            file.unlink()
            deleted = True
    return deleted


def cookie_state(platform: str, folder: Path, now: float) -> dict[str, str | None]:
    file = find_cookie_file(platform, folder)
    if file is None:
        return {"state": "missing", "expires_at": None}
    try:
        login = _read(platform, file.read_text(encoding="utf-8"))
        expires_at = (
            datetime.fromtimestamp(login.expires, tz=timezone.utc).isoformat(timespec="seconds")
            if login.expires is not None
            else None
        )
    except (OSError, ValueError, OverflowError):
        return {"state": "invalid", "expires_at": None}
    if not login.complete:
        return {"state": "invalid", "expires_at": None}
    return {"state": "expired" if login.expired(now) else "ok", "expires_at": expires_at}
