"""ntfy and Telegram channels and the notification texts."""

import json
import urllib.error
from pathlib import Path

import pytest

from app.config import Settings
from app.watch.notify import (
    Notification,
    NotifyError,
    NtfyChannel,
    TelegramChannel,
    auth_notification,
    auth_recovered_notification,
    build_channels,
    deliver,
    failing_notification,
    item_notification,
    recovered_notification,
    summary_notification,
    test_notification as make_test_notification,
)
from app.watch.store import Item, Profile


class FakeOpener:
    def __init__(self, fail_first: int = 0) -> None:
        self.requests = []
        self.fail_first = fail_first

    def __call__(self, request, timeout):
        self.requests.append(request)
        if len(self.requests) <= self.fail_first:
            raise urllib.error.URLError("down")
        return b"{}"

    def body(self, index: int = -1) -> dict:
        return json.loads(self.requests[index].data.decode("utf-8"))


def _profile(platform: str = "instagram", username: str = "ayse") -> Profile:
    return Profile(id=1, platform=platform, username=username, added_at="2026-12-22T09:00:00+00:00", paused=False)


def _item(kind: str = "posts", caption: str | None = None, url: str = "https://www.instagram.com/p/C8a/") -> Item:
    return Item(
        id=1, profile_id=1, key=f"{kind}:1", kind=kind, url=url, caption=caption, thumbnail=None,
        item_date=None, first_seen_at="2026-12-22T10:00:00+00:00", state="pending", notified_at=None,
    )


N = Notification(title="@ayse · Instagram post", body="Çiçek 🌸", click_url="https://e/1")


def test_ntfy_posts_json_utf8_with_token() -> None:
    opener = FakeOpener()
    NtfyChannel("https://ntfy.sh", "gizli-konu", "tk_abc", opener=opener).send(N)
    req = opener.requests[0]
    assert req.full_url == "https://ntfy.sh" and req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer tk_abc"
    assert req.get_header("Content-type") == "application/json; charset=utf-8"
    assert opener.body() == {
        "topic": "gizli-konu", "title": "@ayse · Instagram post", "message": "Çiçek 🌸", "click": "https://e/1",
    }


def test_ntfy_without_token_has_no_auth_header() -> None:
    opener = FakeOpener()
    NtfyChannel("https://ntfy.sh", "t", None, opener=opener).send(N)
    assert opener.requests[0].get_header("Authorization") is None


def test_ntfy_image_attached() -> None:
    opener = FakeOpener()
    NtfyChannel("https://ntfy.sh", "t", None, opener=opener).send(
        Notification("t", "b", "https://e/1", image_url="https://cdn/i.jpg")
    )
    assert opener.body()["attach"] == "https://cdn/i.jpg"


def test_telegram_message_without_image() -> None:
    opener = FakeOpener()
    TelegramChannel("123:ABC", "42", opener=opener).send(N)
    req = opener.requests[0]
    assert req.full_url == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert opener.body() == {"chat_id": "42", "text": "@ayse · Instagram post\nÇiçek 🌸\nhttps://e/1"}


def test_telegram_photo_caption_capped_1024() -> None:
    opener = FakeOpener()
    TelegramChannel("123:ABC", "42", opener=opener).send(
        Notification("t", "ğ" * 2000, "https://e/1", image_url="https://cdn/i.jpg")
    )
    assert opener.requests[0].full_url.endswith("/sendPhoto")
    body = opener.body()
    assert body["photo"] == "https://cdn/i.jpg" and len(body["caption"]) <= 1024
    assert "parse_mode" not in body


@pytest.mark.parametrize("channel_cls,args", [(NtfyChannel, ("https://ntfy.sh", "t", None)), (TelegramChannel, ("1:A", "42"))])
def test_image_failure_retries_without_image(channel_cls, args) -> None:
    opener = FakeOpener(fail_first=1)
    channel_cls(*args, opener=opener).send(Notification("t", "b", "https://e/1", image_url="https://cdn/i.jpg"))
    assert len(opener.requests) == 2
    second = opener.body(1)
    assert "attach" not in second and "photo" not in second


def test_send_failure_raises_notify_error() -> None:
    with pytest.raises(NotifyError):
        NtfyChannel("https://ntfy.sh", "t", None, opener=FakeOpener(fail_first=5)).send(N)


def test_deliver_reports_per_channel() -> None:
    ok = NtfyChannel("https://ntfy.sh", "t", None, opener=FakeOpener())
    bad = TelegramChannel("1:A", "42", opener=FakeOpener(fail_first=5))
    results = deliver([ok, bad], N)
    assert results["ntfy"] is None and isinstance(results["telegram"], str) and results["telegram"]


def _settings(tmp_path: Path, **values) -> Settings:
    return Settings(downloads_dir=tmp_path, config_dir=tmp_path, data_dir=tmp_path, **values)


def test_build_channels_requires_all_fields(tmp_path: Path) -> None:
    assert build_channels(_settings(tmp_path, ntfy_url="https://ntfy.sh", telegram_bot_token="1:A")) == []
    channels = build_channels(
        _settings(tmp_path, ntfy_url="https://ntfy.sh", ntfy_topic="t", telegram_bot_token="1:A", telegram_chat_id="42")
    )
    assert [c.name for c in channels] == ["ntfy", "telegram"]


def test_item_notification_texts() -> None:
    n = item_notification(_profile(), _item(caption="a" * 200))
    assert n.title == "@ayse · Instagram post" and n.body == "a" * 120 + "…"
    assert n.click_url == "https://www.instagram.com/p/C8a/"
    assert item_notification(_profile(), _item(caption="kısa")).body == "kısa"
    assert item_notification(_profile(), _item()).body == "Yeni post"
    story = item_notification(_profile(), _item(kind="stories", caption="x"))
    assert (story.title, story.body) == ("@ayse · Instagram story", "Yeni story")
    assert item_notification(_profile("x", "mehmet"), _item()).title == "@mehmet · X"
    assert item_notification(_profile("tiktok", "zeynep"), _item()).title == "@zeynep · TikTok"
    assert item_notification(_profile("tiktok", "zeynep"), _item(kind="stories")).title == "@zeynep · TikTok story"
    assert item_notification(_profile(), _item(url="")).click_url == "https://www.instagram.com/ayse/"


def test_summary_and_error_texts() -> None:
    s = summary_notification(_profile(), "stories", 5)
    assert (s.title, s.body, s.click_url) == ("@ayse · Instagram", "5 yeni story", "https://www.instagram.com/ayse/")
    assert summary_notification(_profile("x", "m"), "posts", 4).body == "4 yeni post"
    assert failing_notification(_profile("tiktok", "zeynep"), "profil bulunamadı").body == (
        "@zeynep (TikTok) kontrol edilemiyor: profil bulunamadı"
    )
    assert recovered_notification(_profile("tiktok", "zeynep")).body == "@zeynep (TikTok) tekrar çalışıyor"
    assert auth_notification("instagram").body == (
        "Instagram cookie'si geçersiz olabilir: config/cookies/watch/instagram.txt"
    )
    assert auth_notification("x").body.endswith("config/cookies/watch/x.txt")
    assert auth_recovered_notification("x").body == "X cookie'si yeniden çalışıyor"
    t = make_test_notification()
    assert (t.title, t.body) == ("StashNode", "StashNode test bildirimi")


BOT = "123456:" + "A" * 30


def test_find_telegram_chats() -> None:
    from app.watch.notify import find_telegram_chats

    ayse = {"id": 42, "type": "private", "first_name": "Ayşe", "last_name": "K"}
    updates = [
        {"update_id": 1, "message": {"chat": ayse}},
        {"update_id": 2, "message": {"chat": {"id": -100, "type": "group", "title": "Ev"}}},
        {"update_id": 3, "edited_message": {"chat": ayse}},
        {"update_id": 4, "poll": {}},
    ]
    seen = []

    def opener(request, timeout):
        seen.append((request.get_method(), request.full_url))
        return json.dumps({"ok": True, "result": updates}).encode()

    assert find_telegram_chats(BOT, opener) == [{"id": "42", "name": "Ayşe K"}, {"id": "-100", "name": "Ev"}]
    assert seen == [("GET", f"https://api.telegram.org/bot{BOT}/getUpdates")]
    assert find_telegram_chats(BOT, lambda r, t: b'{"ok": true, "result": []}') == []


@pytest.mark.parametrize("code,word", [(401, "anahtarı"), (404, "anahtarı"), (409, "webhook"), (500, "ulaşılamadı")])
def test_find_telegram_chats_errors_hide_the_token(code: int, word: str) -> None:
    from app.watch.notify import find_telegram_chats

    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, code, f"bad {request.full_url}", {}, None)

    with pytest.raises(NotifyError) as caught:
        find_telegram_chats(BOT, opener)
    assert word in str(caught.value) and BOT not in str(caught.value)


def test_telegram_send_error_hides_the_token() -> None:
    def opener(request, timeout):
        raise ValueError(f"bad url {request.full_url}")

    results = deliver([TelegramChannel(BOT, "42", opener=opener)], N)
    assert results["telegram"] and BOT not in results["telegram"]


def test_a_redirecting_address_is_an_error_and_gets_no_token() -> None:
    """urllib would follow it as an empty GET, token included, and call that delivered."""
    import http.server
    import threading

    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(301)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/yeni")
            self.end_headers()

        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(NotifyError) as caught:
            NtfyChannel(f"http://127.0.0.1:{server.server_port}", "t", "tk_abc").send(N)
    finally:
        server.shutdown()
        server.server_close()
    assert seen == [] and f"http://127.0.0.1:{server.server_port}" in str(caught.value)
