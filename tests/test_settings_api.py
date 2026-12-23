"""Password-protected settings API."""

import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import settings_store
from app.config import Settings
from app.main import create_app
from app.watch.notify import NotifyError

PASSWORD = "dogru-parola"
BOT = "123456:" + "A" * 30
BOT2 = "654321:" + "B" * 30
COOKIE = "\t".join([".instagram.com", "TRUE", "/", "TRUE", "4000000000", "sessionid", "cok-gizli"])
X_COOKIE = "\t".join([".x.com", "TRUE", "/", "TRUE", "4000000000", "auth_token", "cok-gizli"])


def _client(tmp_path: Path, **values) -> TestClient:
    settings = Settings(
        downloads_dir=tmp_path / "downloads", config_dir=tmp_path / "config", data_dir=tmp_path / "data",
        download_delay_seconds=0.0, **{"watch_enabled": False, **values},
    )
    return TestClient(create_app(settings=settings, watch_fetcher=lambda *_: []))


def _open(client: TestClient) -> TestClient:
    res = client.post("/settings/password", json={"password": PASSWORD})
    assert res.status_code == 200
    client.headers["X-Settings-Token"] = res.json()["token"]
    return client


@pytest.fixture
def client(tmp_path: Path):
    with _client(tmp_path) as c:
        yield _open(c)


def _channels(client: TestClient) -> dict[str, object]:
    return {c.name: c for c in client.app.state.watch.channels}


def test_first_password_then_login(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        assert c.get("/settings/status").json() == {"password_set": False}
        assert c.post("/settings/login", json={"password": PASSWORD}).status_code == 401
        assert c.post("/settings/password", json={"password": "kisa"}).status_code == 400
        token = c.post("/settings/password", json={"password": PASSWORD}).json()["token"]
        assert c.get("/settings/status").json() == {"password_set": True}
        assert c.get("/settings", headers={"X-Settings-Token": token}).status_code == 200
        assert c.post("/settings/password", json={"password": "baska-parola"}).status_code == 409
        assert c.post("/settings/login", json={"password": "yanlis"}).status_code == 401
        again = c.post("/settings/login", json={"password": PASSWORD}).json()["token"]
        assert c.get("/settings", headers={"X-Settings-Token": again}).status_code == 200
        for _ in range(5):
            c.post("/settings/login", json={"password": "yanlis"})
        assert c.post("/settings/login", json={"password": PASSWORD}).status_code == 429


ROUTES = [
    ("GET", "/settings"), ("PUT", "/settings/ntfy"), ("DELETE", "/settings/ntfy"), ("PUT", "/settings/telegram"),
    ("DELETE", "/settings/telegram"), ("PUT", "/settings/watch"), ("DELETE", "/settings/watch"),
    ("POST", "/settings/telegram/chats"), ("PUT", "/settings/cookies/watch/instagram"),
    ("DELETE", "/settings/cookies/download/instagram"),
]


@pytest.mark.parametrize("method,path", ROUTES)
def test_every_settings_route_needs_a_session(client: TestClient, method: str, path: str) -> None:
    for headers in ({"X-Settings-Token": ""}, {"X-Settings-Token": "uydurma"}):
        assert client.request(method, path, json={}, headers=headers).status_code == 401


def test_downloads_and_watch_do_not_need_the_password(client: TestClient) -> None:
    del client.headers["X-Settings-Token"]
    for path in ("/jobs", "/watch", "/health", "/folders"):
        assert client.get(path).status_code == 200


def test_api_key_is_still_required_when_set(tmp_path: Path) -> None:
    with _client(tmp_path, api_key="anahtar") as c:
        assert c.get("/settings/status").status_code == 401
        assert c.post("/settings/password", json={"password": PASSWORD}).status_code == 401
        assert c.get("/settings/status", headers={"X-API-Key": "anahtar"}).status_code == 200


def test_a_form_from_another_site_cannot_set_the_password(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        res = c.post("/settings/password", content=json.dumps({"password": PASSWORD}), headers={"Content-Type": "text/plain"})
        assert res.status_code == 400 and c.get("/settings/status").json() == {"password_set": False}


def test_empty_settings(client: TestClient) -> None:
    body = client.get("/settings").json()
    assert body["ntfy"] == {"url": None, "topic": None, "token_saved": False, "source": None}
    assert body["telegram"] == {"chat_id": None, "token_saved": False, "source": None}
    assert body["watch"] == {"enabled": False, "interval_minutes": 45, "fast_interval_minutes": 5, "source": "env"}
    missing = {"state": "missing", "expires_at": None}
    assert body["cookies"] == {
        "watch": {"instagram": missing},
        "download": dict.fromkeys(["instagram", "x", "tiktok", "facebook", "youtube"], missing),
    }


def test_secrets_never_come_back(client: TestClient, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    answers = [
        client.put("/settings/ntfy", json={"url": "https://ntfy.sh", "topic": "konu", "token": "tk_gizli"}),
        client.put("/settings/telegram", json={"bot_token": BOT, "chat_id": "42"}),
        client.put("/settings/telegram", json={"bot_token": BOT + " bozuk", "chat_id": "42"}),
        client.put("/settings/cookies/watch/instagram", json={"text": COOKIE}),
        client.put("/settings/cookies/download/x", json={"text": COOKIE}),
        client.put("/settings/cookies/watch/instagram", json=[COOKIE]),
        client.post("/settings/login", json={"password": [PASSWORD]}),
        client.get("/settings"),
    ]
    text = " ".join(a.text for a in answers) + caplog.text
    for secret in ("tk_gizli", BOT, "cok-gizli", PASSWORD):
        assert secret not in text
    body = answers[-1].json()
    assert body["ntfy"] == {"url": "https://ntfy.sh", "topic": "konu", "token_saved": True, "source": "web"}
    assert body["telegram"] == {"chat_id": "42", "token_saved": True, "source": "web"}


def test_saved_channel_works_at_once_and_after_restart(tmp_path: Path) -> None:
    with _client(tmp_path) as c:
        _open(c).put("/settings/telegram", json={"bot_token": BOT, "chat_id": "42"})
        assert c.get("/watch").json()["channels"] == ["telegram"]
        c.put("/settings/watch", json={"enabled": True, "interval_minutes": 60})
        state = c.get("/watch").json()
        assert state["enabled"] is True and state["interval_minutes"] == 60
        assert not c.app.state.watch._task.done()
    with _client(tmp_path) as c:
        state = c.get("/watch").json()
        assert (state["channels"], state["enabled"], state["interval_minutes"]) == (["telegram"], True, 60)
        assert _channels(c)["telegram"].bot_token == BOT


def test_blank_token_keeps_the_saved_one_only_for_the_same_server(client: TestClient) -> None:
    client.put("/settings/ntfy", json={"url": "https://a.example", "topic": "bir", "token": "tk_a"})
    client.put("/settings/ntfy", json={"url": "https://a.example/", "topic": "iki", "token": ""})
    assert (_channels(client)["ntfy"].topic, _channels(client)["ntfy"].token) == ("iki", "tk_a")
    client.put("/settings/ntfy", json={"url": "https://b.example", "topic": "iki"})
    assert _channels(client)["ntfy"].token is None


def test_blank_secret_keeps_the_one_from_the_environment(tmp_path: Path) -> None:
    env = dict(ntfy_url="https://a.example", ntfy_topic="bir", ntfy_token="tk_env", telegram_bot_token=BOT, telegram_chat_id="1")
    with _client(tmp_path, **env) as c:
        body = _open(c).get("/settings").json()
        assert body["ntfy"]["source"] == body["telegram"]["source"] == "env" and body["telegram"]["token_saved"]
        c.put("/settings/ntfy", json={"url": "https://a.example", "topic": "iki"})
        c.put("/settings/telegram", json={"chat_id": "2"})
        ch = _channels(c)
        assert (ch["ntfy"].topic, ch["ntfy"].token) == ("iki", "tk_env")
        assert (ch["telegram"].bot_token, ch["telegram"].chat_id) == (BOT, "2")
        c.put("/settings/ntfy", json={"url": "https://b.example", "topic": "iki"})
        assert _channels(c)["ntfy"].token is None


def test_delete_returns_to_env(tmp_path: Path) -> None:
    with _client(tmp_path, telegram_bot_token=BOT, telegram_chat_id="1") as c:
        _open(c).put("/settings/telegram", json={"bot_token": BOT2, "chat_id": "2"})
        assert _channels(c)["telegram"].bot_token == BOT2
        body = c.delete("/settings/telegram").json()
        assert body["telegram"] == {"chat_id": "1", "token_saved": True, "source": "env"}
        assert _channels(c)["telegram"].bot_token == BOT


@pytest.mark.parametrize("path,body", [
    ("ntfy", {"url": "ntfy.sh", "topic": "a"}), ("ntfy", {"url": "ftp://ntfy.sh", "topic": "a"}),
    ("ntfy", {"url": "https://", "topic": "a"}), ("ntfy", {"url": "https://a b", "topic": "a"}),
    ("ntfy", {"url": "https://a:xx", "topic": "a"}), ("ntfy", {"url": "https://ntfy.sh", "topic": "a/b"}),
    ("ntfy", {"url": "https://ntfy.sh"}), ("ntfy", {"url": 5, "topic": "a"}),
    ("ntfy", {"url": "https://ayse:gizli@ntfy.example", "topic": "a"}), ("ntfy", {"url": "https://ntfy.sh/konum", "topic": "a"}),
    ("ntfy", {"url": "https://ntfy.sh?x=1", "topic": "a"}), ("ntfy", {"url": "https://ntfy.sh#x", "topic": "a"}),
    ("ntfy", {"url": "https://ntfy.sh", "topic": "a", "token": "a\nb"}),
    ("telegram", {"bot_token": "abc", "chat_id": "1"}), ("telegram", {"chat_id": "1"}),
    ("telegram", {"bot_token": BOT, "chat_id": "ayşe"}), ("telegram", {"bot_token": BOT}),
    ("watch", {"enabled": True, "interval_minutes": 14}), ("watch", {"enabled": True, "interval_minutes": 1441}),
    ("watch", {"enabled": "evet", "interval_minutes": 45}), ("watch", {"enabled": True, "interval_minutes": True}),
    ("watch", {}),
    ("watch", {"enabled": True, "interval_minutes": 45, "fast_interval_minutes": 4}),
    ("watch", {"enabled": True, "interval_minutes": 45, "fast_interval_minutes": 1441}),
    ("watch", {"enabled": True, "interval_minutes": 45, "fast_interval_minutes": True}),
    ("watch", {"enabled": True, "interval_minutes": 45, "fast_interval_minutes": None}),
])
def test_bad_values_are_refused(client: TestClient, path: str, body: dict) -> None:
    res = client.put(f"/settings/{path}", json=body)
    assert res.status_code == 400 and isinstance(res.json()["detail"], str)
    assert client.get("/settings").json()[path]["source"] != "web"


def test_unknown_places_are_404(client: TestClient) -> None:
    for path in ("cookies/watch/facebook", "cookies/download/bank"):
        assert client.put(f"/settings/{path}", json={"text": COOKIE}).status_code == 404
    for path in ("cookies/other/x", "password-hash"):
        assert client.put(f"/settings/{path}", json={"text": COOKIE}).status_code == 422


def test_telegram_chats(client: TestClient, monkeypatch) -> None:
    asked = []

    def find(token):
        asked.append(token)
        if token == BOT2:
            raise NotifyError("Bot anahtarı geçersiz.")
        return [{"id": "42", "name": "Ayşe"}]

    monkeypatch.setattr("app.settings_api.find_telegram_chats", find)
    assert client.post("/settings/telegram/chats", json={}).status_code == 400  # no token anywhere
    assert client.post("/settings/telegram/chats", json={"bot_token": BOT}).json() == {"chats": [{"id": "42", "name": "Ayşe"}]}
    client.put("/settings/telegram", json={"bot_token": BOT, "chat_id": "42"})
    assert client.post("/settings/telegram/chats", json={"bot_token": ""}).status_code == 200
    bad = client.post("/settings/telegram/chats", json={"bot_token": BOT2})
    assert bad.status_code == 502 and bad.json()["detail"] == "Bot anahtarı geçersiz."
    assert asked == [BOT, BOT, BOT2]


def test_cookie_upload_status_delete(client: TestClient, tmp_path: Path) -> None:
    folder = tmp_path / "config" / "cookies"
    body = client.put("/settings/cookies/watch/instagram", json={"text": COOKIE}).json()
    assert body["cookies"]["watch"]["instagram"] == {"state": "ok", "expires_at": "2096-10-02T07:06:40+00:00"}
    assert body["cookies"]["download"]["instagram"]["state"] == "missing"
    assert (folder / "watch" / "instagram.txt").is_file() and not (folder / "instagram.txt").exists()
    client.put("/settings/cookies/download/x", json={"text": X_COOKIE})
    assert (folder / "x.txt").is_file() and not (folder / "watch" / "x.txt").exists()
    refused = client.put("/settings/cookies/watch/instagram", json={"text": "merhaba"})
    assert refused.status_code == 400 and (folder / "watch" / "instagram.txt").is_file()
    body = client.delete("/settings/cookies/watch/instagram").json()
    assert body["cookies"]["watch"]["instagram"]["state"] == "missing"
    assert client.get("/health").json()["cookies"]["x"] is True


def test_watch_cookie_upload_makes_waiting_feeds_due(client: TestClient) -> None:
    client.post("/watch/profiles", json={"url": "https://www.instagram.com/ayse/"})
    store = client.app.state.watch.store
    feed = store.feeds_of(1)[1]
    assert feed.kind == "stories"
    far = "2099-01-01T00:00:00+00:00"
    store.save_check(feed.id, now=far, next_check_at=far, failures=0, last_error=None, last_error_auth=False,
                     needs_login=True, error_notified=False, baseline_done=False, success=False)
    client.put("/settings/cookies/download/instagram", json={"text": COOKIE})
    assert store.feeds_of(1)[1].next_check_at == far
    client.put("/settings/cookies/watch/instagram", json={"text": COOKIE})
    assert store.feeds_of(1)[1].next_check_at < far


def test_watch_takes_no_cookie_but_instagrams(client: TestClient) -> None:
    for site in ("x", "tiktok"):
        assert client.put(f"/settings/cookies/watch/{site}", json={"text": X_COOKIE}).status_code == 404
    assert client.put("/settings/cookies/download/x", json={"text": X_COOKIE}).status_code == 200


def test_oversized_cookie_is_refused(client: TestClient) -> None:
    res = client.put("/settings/cookies/watch/instagram", json={"text": COOKIE + "\n" + "#" * 1_100_000})
    assert res.status_code == 400 and "1 MB" in res.json()["detail"]


def test_reset_password_ends_open_sessions(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    assert client.get("/settings").status_code == 200
    assert settings_store.main(["reset-password"]) == 0
    assert client.get("/settings").status_code == 401
    assert client.get("/settings/status").json() == {"password_set": False}


def test_home_page_has_settings_tab(client: TestClient) -> None:
    html = client.get("/").text
    assert 'data-tab="settings"' in html and 'data-panel="settings"' in html
    assert '"/settings/login"' in html and "X-Settings-Token" in html
    assert "Ana hesabınızın cookie'sini yüklemeyin" in html and "Do not upload your main account's cookie" in html
    assert "Instagram indirmeleri bu hesapla yapılmaya başlar" in html
    assert "Instagram downloads will start using this account" in html
    assert html.index('data-panel="settings"') < html.index("<nav") < html.index("</main>")
    for group in ("ntfy", "telegram", "watch"):
        assert f'data-clear="{group}"' in html
    for box in ("ntfytoken", "tgtoken"):  # or a password manager fills the settings password in
        assert f'id="{box}" type="password" autocomplete="new-password"' in html


def test_fast_interval_is_saved_and_used(client: TestClient) -> None:
    body = {"enabled": False, "interval_minutes": 45, "fast_interval_minutes": 10}
    assert client.put("/settings/watch", json=body).json()["watch"] == {**body, "source": "web"}
    assert client.app.state.watch.settings.watch_fast_interval_minutes == 10
    # A page opened before the update does not send it: what was saved stays.
    old_page = client.put("/settings/watch", json={"enabled": False, "interval_minutes": 60}).json()["watch"]
    assert (old_page["interval_minutes"], old_page["fast_interval_minutes"]) == (60, 10)


def test_home_page_has_both_intervals(client: TestClient) -> None:
    html = client.get("/").text
    assert 'id="watchevery" type="number" min="15"' in html and 'id="watchfast" type="number" min="5"' in html
    assert "fast_interval_minutes: Number(" in html and "saved.watch.fast_interval_minutes" in html


def test_saving_the_interval_keeps_the_platform_switches(client: TestClient) -> None:
    client.put("/watch/platforms/x", json={"enabled": False})
    assert client.put("/settings/watch", json={"enabled": False, "interval_minutes": 30}).status_code == 200
    assert client.get("/watch").json()["platforms"]["x"] is False
