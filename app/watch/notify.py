"""Notification channels (ntfy, Telegram) and the texts profile watch sends."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from typing import Any, Callable, Protocol
from urllib.parse import urlsplit

from app.config import Settings
from app.watch.profiles import PLATFORM_LABEL, FeedKind, Platform, display_name, profile_url
from app.watch.store import Item, Profile

logger = logging.getLogger("stashnode.watch")

TIMEOUT_SECONDS = 15.0
CAPTION_CHARS = 120
TELEGRAM_CAPTION_LIMIT = 1024
ALERT_TITLE = "StashNode takip"

Opener = Callable[[urllib.request.Request, float], Any]


@dataclass(frozen=True)
class Notification:
    title: str
    body: str
    click_url: str | None
    image_url: str | None = None


class NotifyError(Exception):
    """A channel could not deliver a notification."""


class Channel(Protocol):
    name: str

    def send(self, notification: Notification) -> None: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would repeat the request elsewhere as an empty GET, token included, and report success."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        parts = urlsplit(newurl)
        port = f":{parts.port}" if parts.port else ""
        raise NotifyError(f"Adres {parts.scheme}://{parts.hostname}{port} adresine yönlendiriyor; ayarlara onu yazın.")


_opener = urllib.request.build_opener(_NoRedirect)


def _urlopen(request: urllib.request.Request, timeout: float) -> bytes:
    with _opener.open(request, timeout=timeout) as response:
        return response.read()


def _post_json(opener: Opener, url: str, payload: dict[str, Any], headers: dict[str, str] | None = None) -> None:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8", **(headers or {})},
        method="POST",
    )
    try:
        opener(request, TIMEOUT_SECONDS)
    except Exception as exc:  # urllib raises URLError, HTTPError, TimeoutError, OSError...
        raise NotifyError(str(exc) or exc.__class__.__name__) from exc


class _ImageFallback:
    """Sends with the picture first; a picture that fails is dropped and the text goes alone."""

    def send(self, notification: Notification) -> None:
        if notification.image_url:
            try:
                self._send(notification)
                return
            except NotifyError as exc:
                logger.info("%s: sending without the picture (%s)", self.name, exc)
                notification = replace(notification, image_url=None)
        self._send(notification)

    def _send(self, notification: Notification) -> None:  # pragma: no cover - overridden
        raise NotImplementedError


class NtfyChannel(_ImageFallback):
    name = "ntfy"

    def __init__(self, url: str, topic: str, token: str | None, opener: Opener | None = None) -> None:
        self.url, self.topic, self.token = url, topic, token
        self._opener = opener or _urlopen

    def _send(self, notification: Notification) -> None:
        # Published as JSON: HTTP headers cannot carry Turkish letters or emoji.
        payload: dict[str, Any] = {"topic": self.topic, "title": notification.title, "message": notification.body}
        if notification.click_url:
            payload["click"] = notification.click_url
        if notification.image_url:
            payload["attach"] = notification.image_url
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
        _post_json(self._opener, self.url, payload, headers)


class TelegramChannel(_ImageFallback):
    name = "telegram"

    def __init__(self, bot_token: str, chat_id: str, opener: Opener | None = None) -> None:
        self.bot_token, self.chat_id = bot_token, chat_id
        self._opener = opener or _urlopen

    def _send(self, notification: Notification) -> None:
        try:
            self._send_to_bot(notification)
        except NotifyError as exc:
            # The token is part of the address, which some errors quote.
            raise NotifyError(str(exc).replace(self.bot_token, "***")) from None

    def _send_to_bot(self, notification: Notification) -> None:
        text = "\n".join(part for part in (notification.title, notification.body, notification.click_url) if part)
        base = f"https://api.telegram.org/bot{self.bot_token}"
        if notification.image_url:
            if len(text) > TELEGRAM_CAPTION_LIMIT:
                text = text[: TELEGRAM_CAPTION_LIMIT - 1] + "…"
            payload = {"chat_id": self.chat_id, "photo": notification.image_url, "caption": text}
            _post_json(self._opener, f"{base}/sendPhoto", payload)
        else:
            _post_json(self._opener, f"{base}/sendMessage", {"chat_id": self.chat_id, "text": text})


def find_telegram_chats(bot_token: str, opener: Opener | None = None) -> list[dict[str, str]]:
    """Chats that wrote to the bot lately, newest first, to pick the chat id from."""
    request = urllib.request.Request(f"https://api.telegram.org/bot{bot_token}/getUpdates")
    try:
        updates = json.loads((opener or _urlopen)(request, TIMEOUT_SECONDS))["result"]
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 404):
            raise NotifyError("Bot anahtarı geçersiz.") from None
        if exc.code == 409:
            raise NotifyError("Bu bot başka bir programa bağlı (webhook). Yeni bir bot oluşturun.") from None
        raise NotifyError(f"Telegram'a ulaşılamadı (HTTP {exc.code}).") from None
    except Exception:  # never quoted: the address carries the token
        raise NotifyError("Telegram'a ulaşılamadı.") from None

    chats: dict[str, str] = {}
    for update in reversed(updates):
        for event in update.values():
            chat = event.get("chat") if isinstance(event, dict) else None
            if not isinstance(chat, dict) or "id" not in chat:
                continue
            person = " ".join(part for part in (chat.get("first_name"), chat.get("last_name")) if part)
            chats.setdefault(str(chat["id"]), chat.get("title") or person or chat.get("username") or str(chat["id"]))
    return [{"id": chat_id, "name": name} for chat_id, name in chats.items()]


def build_channels(settings: Settings) -> list[Channel]:
    channels: list[Channel] = []
    if settings.ntfy_url and settings.ntfy_topic:
        channels.append(NtfyChannel(settings.ntfy_url, settings.ntfy_topic, settings.ntfy_token))
    if settings.telegram_bot_token and settings.telegram_chat_id:
        channels.append(TelegramChannel(settings.telegram_bot_token, settings.telegram_chat_id))
    return channels


def deliver(channels: list[Channel], notification: Notification) -> dict[str, str | None]:
    """Channel name -> None when delivered, else the error text. Never raises."""
    results: dict[str, str | None] = {}
    for channel in channels:
        try:
            channel.send(notification)
            results[channel.name] = None
        except Exception as exc:
            logger.warning("Notification via %s failed: %s", channel.name, exc)
            results[channel.name] = str(exc) or exc.__class__.__name__
    return results


# Texts


def _name(profile: Profile) -> str:
    return display_name(profile.platform, profile.username)


def _title(profile: Profile, kind: FeedKind) -> str:
    label = PLATFORM_LABEL[profile.platform]
    if kind == "avatar":
        return f"{_name(profile)} · {label}"
    if profile.platform == "instagram":
        return f"{_name(profile)} · {label} {'story' if kind == 'stories' else 'post'}"
    if kind == "stories":
        return f"{_name(profile)} · {label} story"
    return f"{_name(profile)} · {label}"


def item_notification(profile: Profile, item: Item) -> Notification:
    if item.kind == "avatar":
        body = "Profil fotoğrafı değişti"
    elif item.kind == "stories":
        body = "Yeni story"
    elif item.caption and item.caption.strip():
        caption = item.caption.strip()
        body = caption if len(caption) <= CAPTION_CHARS else caption[:CAPTION_CHARS] + "…"
    else:
        body = "Yeni post"
    return Notification(
        title=_title(profile, item.kind),
        body=body,
        click_url=item.url or profile_url(profile.platform, profile.username),
        image_url=item.thumbnail,
    )


def summary_notification(profile: Profile, kind: FeedKind, count: int) -> Notification:
    noun = {"stories": "story", "avatar": "profil fotoğrafı"}.get(kind, "post")
    return Notification(
        title=f"{_name(profile)} · {PLATFORM_LABEL[profile.platform]}",
        body=f"{count} yeni {noun}",
        click_url=profile_url(profile.platform, profile.username),
    )


def failing_notification(profile: Profile, reason: str) -> Notification:
    return Notification(
        title=ALERT_TITLE,
        body=f"{_name(profile)} ({PLATFORM_LABEL[profile.platform]}) kontrol edilemiyor: {reason}",
        click_url=profile_url(profile.platform, profile.username),
    )


def recovered_notification(profile: Profile) -> Notification:
    return Notification(
        title=ALERT_TITLE,
        body=f"{_name(profile)} ({PLATFORM_LABEL[profile.platform]}) tekrar çalışıyor",
        click_url=profile_url(profile.platform, profile.username),
    )


def auth_notification(platform: Platform) -> Notification:
    return Notification(
        title=ALERT_TITLE,
        body=f"{PLATFORM_LABEL[platform]} cookie'si geçersiz olabilir: config/cookies/watch/{platform}.txt",
        click_url=None,
    )


def auth_recovered_notification(platform: Platform) -> Notification:
    return Notification(title=ALERT_TITLE, body=f"{PLATFORM_LABEL[platform]} cookie'si yeniden çalışıyor", click_url=None)


def refused_notification(profile: Profile) -> Notification:
    """For platforms read without a login: they usually refuse every account at once."""
    label = PLATFORM_LABEL[profile.platform]
    return Notification(
        title=ALERT_TITLE,
        body=f"{label} hesapları girişsiz kontrol edilemiyor (ör. {_name(profile)})",
        click_url=profile_url(profile.platform, profile.username),
    )


def readable_notification(platform: Platform) -> Notification:
    return Notification(
        title=ALERT_TITLE, body=f"{PLATFORM_LABEL[platform]} hesapları yeniden kontrol edilebiliyor", click_url=None
    )


def test_notification() -> Notification:
    return Notification(title="StashNode", body="StashNode test bildirimi", click_url=None)


test_notification.__test__ = False  # not a pytest test
