"""HTTP routes of the settings page, behind their own password.

Nothing here answers with a secret: tokens are reported as saved or not, cookies by state.
Bodies are read by hand because FastAPI's own validation errors repeat the input.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Annotated, Any, Callable, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool

from app.config import MIN_WATCH_FAST_INTERVAL, MIN_WATCH_INTERVAL, Settings
from app.cookie_files import SITES, CookieFileError, cookie_state, delete_cookie, save_cookie
from app.settings_store import (
    LoginLocked,
    PasswordAlreadySet,
    SettingsAuth,
    SettingsStore,
    effective_settings,
)
from app.watch.notify import NotifyError, build_channels, find_telegram_chats
from app.watch.profiles import COOKIE_PLATFORMS
from app.watch.service import WatchService

Group = Literal["ntfy", "telegram", "watch"]
Scope = Literal["watch", "download"]

MAX_COOKIE_CHARS = 1_000_000
MAX_BODY_BYTES = 5_000_000  # a cookie file of the allowed size, JSON-escaped
MAX_INTERVAL = 1440

_TOPIC = re.compile(r"[A-Za-z0-9_-]{1,64}")
_NTFY_TOKEN = re.compile(r"[\x21-\x7e]{1,200}")
_BOT_TOKEN = re.compile(r"\d{3,20}:[A-Za-z0-9_-]{20,100}")
_CHAT_ID = re.compile(r"-?\d{1,20}|@[A-Za-z0-9_]{4,64}")


def _bad(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


async def _body(request: Request) -> dict[str, Any]:
    # A page on another site can post plain text without asking the browser first, JSON it cannot.
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise _bad("İstek JSON olmalı.")
    raw = bytearray()
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > MAX_BODY_BYTES:
            raise _bad("Dosya en fazla 1 MB olabilir.")
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise _bad("İstek okunamadı.")
    return data


def _text(data: dict[str, Any], field: str) -> str:
    value = data.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _bad("İstek okunamadı.")
    return value.strip()


def _ntfy_values(data: dict[str, Any], current: Settings) -> dict[str, str | None]:
    url = _text(data, "url").rstrip("/")
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname) and (parts.port or 1) > 0
    except ValueError:
        valid = False
    if valid and (parts.username is not None or parts.password is not None):
        raise _bad("Adrese kullanıcı adı veya parola yazmayın; erişim anahtarını kendi kutusuna girin.")
    if valid and (parts.path or "?" in url or "#" in url):
        raise _bad("Yalnızca sunucu adresini yazın (ör. https://ntfy.sh); konuyu kendi kutusuna girin.")
    if not valid or len(url) > 300 or re.search(r"[\s\x00-\x1f\x7f]", url):
        raise _bad("ntfy adresi http:// veya https:// ile başlamalı (ör. https://ntfy.sh).")
    topic = _text(data, "topic")
    if not _TOPIC.fullmatch(topic):
        raise _bad("ntfy konusu yalnızca İngilizce harf, rakam, - ve _ içerebilir (en fazla 64 karakter).")
    token = _text(data, "token")
    if token and not _NTFY_TOKEN.fullmatch(token):
        raise _bad("ntfy anahtarı geçersiz.")
    if not token and url == current.ntfy_url:
        token = current.ntfy_token or ""  # left blank: keep it, but never hand it to another server
    return {"url": url, "topic": topic, "token": token or None}


def _bot_token(data: dict[str, Any], current: Settings) -> str:
    token = _text(data, "bot_token") or current.telegram_bot_token or ""
    if not _BOT_TOKEN.fullmatch(token):
        raise _bad("Telegram bot anahtarı geçersiz. BotFather'ın verdiği anahtarı olduğu gibi yapıştırın.")
    return token


def _telegram_values(data: dict[str, Any], current: Settings) -> dict[str, str | None]:
    token = _bot_token(data, current)
    chat = _text(data, "chat_id")
    if not _CHAT_ID.fullmatch(chat):
        raise _bad("Telegram sohbeti bir sayı veya @kanaladı olmalı. Bulmak için botunuza mesaj atıp Bul'a basın.")
    return {"bot_token": token, "chat_id": chat}


def _interval(value: Any, minimum: int, name: str) -> str:
    if type(value) is not int or not minimum <= value <= MAX_INTERVAL:
        raise _bad(f"{name} {minimum} ile {MAX_INTERVAL} dakika arasında olmalı.")
    return str(value)


def _watch_values(data: dict[str, Any], current: Settings) -> dict[str, str | None]:
    enabled = data.get("enabled")
    if not isinstance(enabled, bool):
        raise _bad("Takip açık veya kapalı olmalı.")
    # A page opened before an update does not send the fast interval: keep the one in use.
    fast = data.get("fast_interval_minutes", current.watch_fast_interval_minutes)
    return {
        "enabled": "1" if enabled else "0",
        "interval_minutes": _interval(data.get("interval_minutes"), MIN_WATCH_INTERVAL, "Instagram ve TikTok kontrol aralığı"),
        "fast_interval_minutes": _interval(fast, MIN_WATCH_FAST_INTERVAL, "X ve YouTube kontrol aralığı"),
    }


_VALUES: dict[str, Callable[[dict[str, Any], Settings], dict[str, str | None]]] = {
    "ntfy": _ntfy_values,
    "telegram": _telegram_values,
    "watch": _watch_values,
}


def _platforms(scope: Scope) -> tuple[str, ...]:
    return COOKIE_PLATFORMS if scope == "watch" else tuple(SITES)


def _folder(base: Settings, scope: Scope) -> Path:
    return base.watch_cookies_dir if scope == "watch" else base.cookies_dir


def _view(base: Settings, store: SettingsStore) -> dict[str, Any]:
    now = time.time()
    current = effective_settings(base, store)

    def source(group: str, *env_values: str | None) -> str | None:
        if store.group(group) is not None:
            return "web"
        return "env" if any(env_values) else None

    return {
        "ntfy": {
            "url": current.ntfy_url,
            "topic": current.ntfy_topic,
            "token_saved": current.ntfy_token is not None,
            "source": source("ntfy", base.ntfy_url, base.ntfy_topic, base.ntfy_token),
        },
        "telegram": {
            "chat_id": current.telegram_chat_id,
            "token_saved": current.telegram_bot_token is not None,
            "source": source("telegram", base.telegram_bot_token, base.telegram_chat_id),
        },
        "watch": {
            "enabled": current.watch_enabled,
            "interval_minutes": current.watch_interval_minutes,
            "fast_interval_minutes": current.watch_fast_interval_minutes,
            "source": source("watch", "default"),
        },
        "cookies": {
            scope: {platform: cookie_state(platform, _folder(base, scope), now) for platform in _platforms(scope)}
            for scope in ("watch", "download")
        },
    }


def _require_session(
    request: Request, token: Annotated[str | None, Header(alias="X-Settings-Token")] = None
) -> None:
    auth: SettingsAuth = request.app.state.settings_auth
    if not auth.valid(token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Ayarlar için parolayla giriş yapın.")


def build_settings_router(require_api_key: Callable[..., None]) -> APIRouter:
    router = APIRouter(prefix="/settings", dependencies=[Depends(require_api_key)], tags=["settings"])
    session = [Depends(_require_session)]
    lock = asyncio.Lock()  # one change at a time, so the running service ends on the last one saved

    def parts(request: Request) -> tuple[Settings, SettingsStore, WatchService]:
        state = request.app.state
        return state.settings, state.settings_store, state.watch

    async def view(request: Request) -> dict[str, Any]:
        base, store, _ = parts(request)
        return await run_in_threadpool(_view, base, store)

    async def apply(request: Request) -> None:
        base, store, watch = parts(request)
        current = effective_settings(base, store)
        await watch.apply(current, build_channels(current))

    @router.get("/status")
    async def settings_status(request: Request) -> dict[str, bool]:
        return {"password_set": request.app.state.settings_auth.password_set()}

    @router.post("/password")
    async def set_password(request: Request) -> dict[str, str]:
        password = (await _body(request)).get("password")
        if not isinstance(password, str):
            raise _bad("Parola girin.")
        try:
            return {"token": await run_in_threadpool(request.app.state.settings_auth.set_password, password)}
        except ValueError as exc:
            raise _bad(str(exc)) from exc
        except PasswordAlreadySet as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, "Parola zaten belirlenmiş. Giriş yapın.") from exc

    @router.post("/login")
    async def login(request: Request) -> dict[str, str]:
        password = (await _body(request)).get("password")
        if not isinstance(password, str):
            raise _bad("Parola girin.")
        try:
            token = await run_in_threadpool(request.app.state.settings_auth.login, password)
        except LoginLocked as exc:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS, "Çok fazla yanlış deneme. Bir dakika sonra yeniden deneyin."
            ) from exc
        if token is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Parola yanlış.")
        return {"token": token}

    @router.get("", dependencies=session)
    async def read_settings(request: Request) -> dict[str, Any]:
        return await view(request)

    @router.post("/telegram/chats", dependencies=session)
    async def telegram_chats(request: Request) -> dict[str, Any]:
        base, store, _ = parts(request)
        token = _bot_token(await _body(request), effective_settings(base, store))
        try:
            return {"chats": await run_in_threadpool(find_telegram_chats, token)}
        except NotifyError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    @router.put("/cookies/{scope}/{platform}", dependencies=session)
    async def upload_cookie(request: Request, scope: Scope, platform: str) -> dict[str, Any]:
        base, _, watch = parts(request)
        if platform not in _platforms(scope):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Bilinmeyen site.")
        text = (await _body(request)).get("text")
        if not isinstance(text, str):
            raise _bad("Dosya okunamadı.")
        if len(text) > MAX_COOKIE_CHARS:
            raise _bad("Dosya en fazla 1 MB olabilir.")
        async with lock:
            try:
                await run_in_threadpool(save_cookie, platform, text, _folder(base, scope), time.time())
            except CookieFileError as exc:
                raise _bad(str(exc)) from exc
            if scope == "watch":
                watch.cookie_changed(platform)  # type: ignore[arg-type]
        return await view(request)

    @router.delete("/cookies/{scope}/{platform}", dependencies=session)
    async def remove_cookie(request: Request, scope: Scope, platform: str) -> dict[str, Any]:
        base, _, _ = parts(request)
        if platform not in _platforms(scope):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Bilinmeyen site.")
        async with lock:
            await run_in_threadpool(delete_cookie, platform, _folder(base, scope))
        return await view(request)

    @router.put("/{group}", dependencies=session)
    async def save_group(request: Request, group: Group) -> dict[str, Any]:
        base, store, _ = parts(request)
        data = await _body(request)
        async with lock:
            store.set_group(group, _VALUES[group](data, effective_settings(base, store)))
            await apply(request)
        return await view(request)

    @router.delete("/{group}", dependencies=session)
    async def clear_group(request: Request, group: Group) -> dict[str, Any]:
        _, store, _ = parts(request)
        async with lock:
            store.clear_group(group)
            await apply(request)
        return await view(request)

    return router
