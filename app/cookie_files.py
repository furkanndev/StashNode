"""Cookie files: finding them, taking uploads safely, and lending them to downloads."""

from __future__ import annotations

import logging
import math
import os
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("stashnode.cookies")

_HTTP_ONLY = "#HttpOnly_"
_HEADER = "# Netscape HTTP Cookie File\n"
_LAST_EXPIRY = 253_402_300_799  # the end of year 9999
_LOCK = threading.Lock()  # uploads, deletions and downloads handing cookies back

_COOKIE_CANDIDATES: dict[str, tuple[str, ...]] = {
    "instagram": ("instagram.txt", "instagram_cookies.txt"),
    "x": ("x.txt", "x_cookies.txt", "twitter.txt", "twitter_cookies.txt"),
    "tiktok": ("tiktok.txt", "tiktok_cookies.txt"),
    "facebook": ("facebook.txt", "facebook_cookies.txt"),
    "youtube": ("youtube.txt", "youtube_cookies.txt"),
}

# platform -> (its domains, the cookies that together mean "signed in")
SITES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "instagram": (("instagram.com",), ("sessionid",)),
    "x": (("x.com", "twitter.com"), ("auth_token",)),
    "tiktok": (("tiktok.com",), ("sessionid",)),
    "facebook": (("facebook.com",), ("c_user", "xs")),
    "youtube": (("youtube.com",), ("LOGIN_INFO",)),
}


def find_cookie_file(platform: str, cookies_dir: Path) -> Path | None:
    """Return the first non-empty Netscape cookie file found for the platform."""
    for name in _COOKIE_CANDIDATES.get(platform, ()):
        candidate = cookies_dir / name
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


class CookieFileError(ValueError):
    """The file cannot be used; the message is shown to the user and never quotes the file."""


@dataclass(frozen=True)
class _Cookie:
    http_only: bool
    domain: str
    path: str
    secure: bool
    expires: int  # 0: ends with the browser session
    name: str
    value: str

    def line(self) -> str:
        """Written out anew: readers reject lines whose columns disagree and quote them in their errors."""
        flag = {True: "TRUE", False: "FALSE"}
        columns = [self.domain, flag[self.domain.startswith(".")], self.path, flag[self.secure],
                   str(self.expires), self.name, self.value]
        return (_HTTP_ONLY if self.http_only else "") + "\t".join(columns)

    def of(self, sites: tuple[str, ...]) -> bool:
        domain = self.domain.lstrip(".")
        return any(domain == site or domain.endswith("." + site) for site in sites)


def _parse(text: str) -> list[_Cookie]:
    cookies: list[_Cookie] = []
    for raw in text.removeprefix("\ufeff").split("\n"):
        line = raw.rstrip("\r")
        fields = line.removeprefix(_HTTP_ONLY).split("\t")
        if len(fields) != 7 or not fields[0].strip(".") or fields[0].startswith("#") or not fields[5]:
            continue
        try:
            expires = float(fields[4] or 0)
        except ValueError:
            continue
        if expires > 100_000_000_000:
            expires /= 1000  # some exporters write milliseconds
        if math.isnan(expires) or expires > _LAST_EXPIRY:
            continue
        cookies.append(_Cookie(
            http_only=line.startswith(_HTTP_ONLY), domain=fields[0].lower(), path=fields[2] or "/",
            secure=fields[3].upper() == "TRUE", expires=max(0, int(expires)), name=fields[5], value=fields[6],
        ))
    return cookies


def _render(cookies: list[_Cookie]) -> str:
    return _HEADER + "".join(cookie.line() + "\n" for cookie in cookies)


@dataclass(frozen=True)
class _Login:
    """What the site's own cookies say about the session in them."""

    cookies: list[_Cookie]
    complete: bool
    expires: float | None  # None: ends with the browser session

    def expired(self, now: float) -> bool:
        return self.expires is not None and self.expires <= now


def _login(platform: str, cookies: list[_Cookie]) -> _Login:
    domains, required = SITES[platform]
    own = [cookie for cookie in cookies if cookie.of(domains)]
    found: dict[str, float] = {}  # login cookie -> latest expiry, infinity for a session cookie
    for cookie in own:
        if cookie.name in required and cookie.value:
            found[cookie.name] = max(found.get(cookie.name, 0.0), cookie.expires or math.inf)
    earliest = min(found.values(), default=math.inf)
    return _Login(own, all(name in found for name in required), None if earliest == math.inf else earliest)


def clean_cookie_text(platform: str, text: str, now: float) -> str:
    """The site's own lines only: exporters often write every site's session into one file."""
    login = _login(platform, _parse(text))
    if not login.cookies:
        raise CookieFileError(f"Dosyada {SITES[platform][0][0]} cookie'si bulunamadı. Netscape biçiminde bir cookies.txt seçin.")
    if not login.complete:
        raise CookieFileError("Dosyada giriş bilgisi yok. Siteye giriş yaptıktan sonra dosyayı yeniden dışa aktarın.")
    if login.expired(now):
        raise CookieFileError("Dosyadaki oturumun süresi dolmuş. Siteye yeniden giriş yapıp dosyayı dışa aktarın.")
    return _render(login.cookies)


def save_cookie(platform: str, text: str, folder: Path, now: float) -> None:
    """Replace the platform's file in one step; a refused or failed upload leaves the old one."""
    cleaned = clean_cookie_text(platform, text, now)
    with _LOCK:
        _replace(folder / f"{platform}.txt", cleaned)


def _replace(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".cookie-")  # created readable by its owner only
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def delete_cookie(platform: str, folder: Path) -> bool:
    deleted = False
    with _LOCK:
        for name in _COOKIE_CANDIDATES[platform]:
            file = folder / name
            if file.is_file():
                file.unlink()
                deleted = True
    return deleted


class WorkingCopy:
    """A cookie file lent to one download.

    yt-dlp rewrites the file it was given when it ends. On the shared file that would undo an
    upload or a deletion made meanwhile, so it gets a copy, and what it refreshed goes back only
    while the original is still the one it was copied from.
    """

    def __init__(self, platform: str, original: Path, path: Path) -> None:
        self.path = path
        self._platform = platform
        self._original = original
        self._bytes = original.read_bytes()
        self._cookies = _parse(self._bytes.decode("utf-8", errors="replace"))
        _replace(path, _render(self._cookies))

    def give_back(self) -> None:
        try:
            after = _parse(self.path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return
        self.path.unlink(missing_ok=True)
        known = SITES[self._platform][0] + tuple({cookie.domain.lstrip(".") for cookie in self._cookies})
        after = [cookie for cookie in after if cookie.of(known)]

        def content(cookies: list[_Cookie]) -> set[tuple]:
            return {(c.domain, c.path, c.expires, c.name, c.value) for c in cookies}

        logged_out = _login(self._platform, self._cookies).complete and not _login(self._platform, after).complete
        if logged_out or not after or content(after) == content(self._cookies):
            return
        try:
            with _LOCK:
                if self._original.is_file() and self._original.read_bytes() == self._bytes:
                    _replace(self._original, _render(after))
        except OSError as exc:  # e.g. a read-only cookie folder: the download itself is fine
            logger.warning("Refreshed cookies could not be saved: %s", type(exc).__name__)


def cookie_state(platform: str, folder: Path, now: float) -> dict[str, str | None]:
    file = find_cookie_file(platform, folder)
    if file is None:
        return {"state": "missing", "expires_at": None}
    try:
        login = _login(platform, _parse(file.read_text(encoding="utf-8")))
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
