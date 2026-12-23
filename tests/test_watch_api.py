"""Profile watch HTTP API."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.watch.notify import NotifyError
from app.watch.store import NewItem


class FakeChannel:
    def __init__(self, name: str, fail: bool = False) -> None:
        self.name, self.fail, self.sent = name, fail, []

    def send(self, notification) -> None:
        if self.fail:
            raise NotifyError("down")
        self.sent.append(notification)


def no_fetch(platform, user, kind, cookie_file):
    return []


def _client(tmp_path: Path, *, api_key: str | None = None, channels=None) -> TestClient:
    settings = Settings(
        downloads_dir=tmp_path / "downloads", config_dir=tmp_path / "config", data_dir=tmp_path / "data",
        api_key=api_key, download_delay_seconds=0.0, watch_enabled=False,
    )
    app = create_app(settings=settings, watch_fetcher=no_fetch, watch_channels=[] if channels is None else channels)
    return TestClient(app)


def test_watch_crud_flow(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        res = client.post("/watch/profiles", json={"url": "https://www.instagram.com/Ayse/"})
        assert res.status_code == 201
        profile = res.json()
        assert (profile["platform"], profile["username"], profile["paused"]) == ("instagram", "ayse", False)
        assert profile["profile_url"] == "https://www.instagram.com/ayse/"
        assert [f["kind"] for f in profile["feeds"]] == ["posts", "stories"]
        assert {f["status"] for f in profile["feeds"]} == {"waiting"}
        assert profile["last_item"] is None

        state = client.get("/watch").json()
        assert state["enabled"] is False and state["interval_minutes"] == 45
        assert state["fast_interval_minutes"] == 5
        assert state["channels"] == [] and state["cookies"] == {"instagram": False}
        assert [p["username"] for p in state["profiles"]] == ["ayse"]

        pid = profile["id"]
        paused = client.post(f"/watch/profiles/{pid}/pause").json()
        assert paused["paused"] is True and {f["status"] for f in paused["feeds"]} == {"paused"}
        assert client.post(f"/watch/profiles/{pid}/resume").json()["paused"] is False

        assert client.delete(f"/watch/profiles/{pid}").json() == {"deleted": True}
        missing = client.delete(f"/watch/profiles/{pid}")
        assert missing.status_code == 404 and missing.json()["detail"] == "Hesap bulunamadı."
        assert client.post(f"/watch/profiles/{pid}/pause").status_code == 404


def test_add_rejects_post_link_400(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        res = client.post("/watch/profiles", json={"url": "https://www.instagram.com/p/C8abc/"})
        assert res.status_code == 400 and res.json()["detail"].startswith("Profil linki girin")


def test_add_duplicate_409(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        client.post("/watch/profiles", json={"url": "https://x.com/mehmet"})
        res = client.post("/watch/profiles", json={"url": "https://twitter.com/Mehmet"})
        assert res.status_code == 409 and res.json()["detail"] == "Bu hesap zaten takipte."


def test_check_rate_limit_429(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        pid = client.post("/watch/profiles", json={"url": "https://www.tiktok.com/@zeynep"}).json()["id"]
        assert client.post(f"/watch/profiles/{pid}/check").status_code == 200
        res = client.post(f"/watch/profiles/{pid}/check")
        assert res.status_code == 429
        assert res.json()["detail"] == "Bu hesap en fazla 2 dakikada bir kontrol edilebilir."


def test_items_endpoint_limits(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        pid = client.post("/watch/profiles", json={"url": "https://www.tiktok.com/@zeynep"}).json()["id"]
        store = client.app.state.watch.store
        store.add_items(pid, [NewItem(f"posts:{n}", "posts", f"https://e/{n}", "cap", None, None) for n in range(30)],
                        "logged", "2026-12-22T10:00:00+00:00")
        items = client.get(f"/watch/profiles/{pid}/items").json()
        assert len(items) == 20
        assert set(items[0]) == {"kind", "url", "caption", "item_date", "first_seen_at", "state"}
        assert len(client.get(f"/watch/profiles/{pid}/items?limit=100").json()) == 30
        assert client.get(f"/watch/profiles/{pid}/items?limit=0").status_code == 422
        assert client.get(f"/watch/profiles/{pid}/items?limit=101").status_code == 422
        assert client.get("/watch/profiles/999/items").status_code == 404
        last = client.get("/watch").json()["profiles"][0]["last_item"]
        assert last["kind"] == "posts" and last["url"].startswith("https://e/")


def test_test_notification_results(tmp_path: Path) -> None:
    with _client(tmp_path, channels=[FakeChannel("ntfy"), FakeChannel("telegram", fail=True)]) as client:
        body = client.post("/watch/test-notification").json()
        assert body["results"]["ntfy"] is None and body["results"]["telegram"]
        assert client.get("/watch").json()["channels"] == ["ntfy", "telegram"]
    with _client(tmp_path / "none") as client:
        assert client.post("/watch/test-notification").json() == {"results": {}}


def test_watch_requires_api_key(tmp_path: Path) -> None:
    with _client(tmp_path, api_key="secret") as client:
        calls = [
            ("get", "/watch"), ("post", "/watch/profiles"), ("delete", "/watch/profiles/1"),
            ("post", "/watch/profiles/1/check"), ("get", "/watch/profiles/1/items"), ("post", "/watch/test-notification"),
        ]
        for method, path in calls:
            assert getattr(client, method)(path).status_code == 401, path
        ok = client.post("/watch/profiles", json={"url": "https://x.com/m"}, headers={"X-API-Key": "secret"})
        assert ok.status_code == 201


def test_health_includes_watch(tmp_path: Path) -> None:
    with _client(tmp_path, channels=[FakeChannel("telegram")]) as client:
        client.post("/watch/profiles", json={"url": "https://x.com/m"})
        assert client.get("/health").json()["watch"] == {"enabled": False, "profiles": 1, "channels": ["telegram"]}


def test_watch_uses_only_watch_cookie_folder(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        cookies = tmp_path / "config" / "cookies"
        (cookies / "instagram.txt").write_text("x", encoding="utf-8")
        assert client.get("/watch").json()["cookies"]["instagram"] is False
        (cookies / "watch" / "instagram.txt").write_text("x", encoding="utf-8")
        assert client.get("/watch").json()["cookies"]["instagram"] is True
        assert client.get("/health").json()["cookies"]["instagram"] is True  # downloads: config/cookies only


def test_home_page_has_watch_section(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        html = client.get("/").text
        assert 'id="watch"' in html and 'id="watchform"' in html and 'api("/watch")' in html
        assert '<h2 lang="tr">Profil takibi</h2>' in html and '<h2 lang="en">Profile watch</h2>' in html


def _add_items(client, url: str, kind: str, count: int, state: str = "logged", start: int = 0) -> int:
    pid = client.post("/watch/profiles", json={"url": url}).json()["id"] if start == 0 else start
    store = client.app.state.watch.store
    store.add_items(pid, [NewItem(f"{kind}:{n}", kind, f"https://e/{kind}/{n}", f"cap {n}", None, None)
                          for n in range(count)], state, "2026-12-22T10:00:00+00:00")
    return pid


def test_notifications_without_after_only_cursor(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        assert client.get("/watch/notifications").json() == {"last_id": 0, "notifications": []}
        _add_items(client, "https://www.tiktok.com/@zeynep", "posts", 2)
        body = client.get("/watch/notifications").json()
        assert body["notifications"] == [] and body["last_id"] == client.app.state.watch.store.max_item_id()


def test_notifications_after_cursor(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _add_items(client, "https://www.instagram.com/ayse/", "posts", 2)
        body = client.get("/watch/notifications?after=0").json()
        assert [(n["title"], n["body"], n["click_url"]) for n in body["notifications"]] == [
            ("@ayse · Instagram post", "cap 0", "https://e/posts/0"),
            ("@ayse · Instagram post", "cap 1", "https://e/posts/1"),
        ]
        assert body["notifications"][0]["first_seen_at"] == "2026-12-22T10:00:00+00:00"
        assert set(body["notifications"][0]) == {"title", "body", "click_url", "image_url", "first_seen_at"}
        again = client.get(f"/watch/notifications?after={body['last_id']}").json()
        assert again == {"last_id": body["last_id"], "notifications": []}


def test_notifications_skip_silent(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _add_items(client, "https://www.tiktok.com/@zeynep", "posts", 2, state="silent")
        assert client.get("/watch/notifications?after=0").json()["notifications"] == []


def test_notifications_summary_over_three(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _add_items(client, "https://www.instagram.com/ayse/", "stories", 5)
        [n] = client.get("/watch/notifications?after=0").json()["notifications"]
        assert (n["title"], n["body"], n["click_url"]) == ("@ayse · Instagram", "5 yeni story", "https://www.instagram.com/ayse/")


def test_notifications_limit_50(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        pid = _add_items(client, "https://www.tiktok.com/@zeynep", "posts", 3)
        _add_items(client, "", "stories", 57, start=pid)
        store = client.app.state.watch.store
        first = client.get("/watch/notifications?after=0").json()
        ids = [i.id for i in store.items_after(0, 100)]
        assert first["last_id"] == ids[49]
        assert len(first["notifications"]) == 4  # 3 posts one by one, 47 stories as one summary
        second = client.get(f"/watch/notifications?after={first['last_id']}").json()
        assert second["last_id"] == ids[-1] and [n["body"] for n in second["notifications"]] == ["10 yeni story"]


def test_notifications_requires_api_key(tmp_path: Path) -> None:
    with _client(tmp_path, api_key="secret") as client:
        assert client.get("/watch/notifications").status_code == 401


def test_notifications_cursor_ahead_of_server_starts_again(tmp_path: Path) -> None:
    # e.g. the server's database was reset: a cursor past the last item must not stick.
    with _client(tmp_path) as client:
        _add_items(client, "https://www.tiktok.com/@zeynep", "posts", 2)
        top = client.app.state.watch.store.max_item_id()
        assert client.get("/watch/notifications?after=999").json() == {"last_id": top, "notifications": []}


def test_platform_switch_is_kept_after_restart(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        pid = client.post("/watch/profiles", json={"url": "https://x.com/m"}).json()["id"]
        assert set(client.get("/watch").json()["platforms"].values()) == {True}
        state = client.put("/watch/platforms/x", json={"enabled": False}).json()
        assert state["platforms"]["x"] is False and state["platforms"]["instagram"] is True
        assert state["profiles"][0]["feeds"][0]["status"] == "off"
        refused = client.post(f"/watch/profiles/{pid}/check")
        assert refused.status_code == 409 and refused.json()["detail"] == "Bu platformun takibi kapalı."
        assert client.put("/watch/platforms/facebook", json={"enabled": False}).status_code == 404
        assert client.put("/watch/platforms/x", json={}).status_code == 422
    with _client(tmp_path) as client:
        assert client.get("/watch").json()["platforms"]["x"] is False
        assert client.put("/watch/platforms/x", json={"enabled": True}).json()["platforms"]["x"] is True
        assert client.post(f"/watch/profiles/{pid}/check").status_code == 200


def test_platform_switch_requires_api_key(tmp_path: Path) -> None:
    with _client(tmp_path, api_key="secret") as client:
        assert client.put("/watch/platforms/x", json={"enabled": False}).status_code == 401
        assert client.get("/watch", headers={"X-API-Key": "secret"}).json()["platforms"]["x"] is True


def test_youtube_channel_is_named_without_its_link_form(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        out = client.post("/watch/profiles", json={"url": "https://www.youtube.com/c/Ornek/videos"}).json()
        assert (out["platform"], out["username"], out["display_name"]) == ("youtube", "c/ornek", "ornek")
        assert client.get("/watch").json()["platforms"]["youtube"] is True
        client.app.state.watch.store.add_items(
            out["id"], [NewItem("posts:1", "posts", "https://e/1", "Video", None, None)], "logged", "2026-12-22T10:00:00+00:00"
        )
        [note] = client.get("/watch/notifications?after=0").json()["notifications"]
        assert (note["title"], note["body"]) == ("ornek · YouTube", "Video")


def test_no_desktop_notifications_for_a_switched_off_platform(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        _add_items(client, "https://www.tiktok.com/@zeynep", "posts", 1)
        _add_items(client, "https://x.com/m", "posts", 2)
        client.put("/watch/platforms/x", json={"enabled": False})
        body = client.get("/watch/notifications?after=0").json()
        assert [n["title"] for n in body["notifications"]] == ["@zeynep · TikTok"]
        assert body["last_id"] == client.app.state.watch.store.max_item_id()


def test_adding_an_account_twice_does_not_lock_the_database(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        for expected in (201, 409):
            assert client.post("/watch/profiles", json={"url": "https://x.com/ornek"}).status_code == expected
        assert not client.app.state.watch.store._conn.in_transaction  # others would wait 30 s, then fail
        assert client.put("/watch/platforms/x", json={"enabled": False}).status_code == 200
