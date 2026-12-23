"""Web settings, the settings password and its sessions."""

from pathlib import Path

import pytest

from app import settings_store
from app.config import Settings
from app.settings_store import (
    LoginLocked,
    PasswordAlreadySet,
    SettingsAuth,
    SettingsStore,
    effective_settings,
)

PASSWORD = "dogru-parola"


class Clock:
    now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_settings(tmp_path: Path = Path("x"), **values) -> Settings:
    return Settings(downloads_dir=tmp_path, config_dir=tmp_path, data_dir=tmp_path, **values)


@pytest.fixture
def store(tmp_path: Path):
    s = SettingsStore(tmp_path / "db.sqlite")
    yield s
    s.close()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def auth(store: SettingsStore, clock: Clock) -> SettingsAuth:
    return SettingsAuth(store, clock=clock)


def test_nothing_saved_leaves_the_environment(store: SettingsStore) -> None:
    base = make_settings(ntfy_url="https://old", watch_interval_minutes=30)
    assert store.group("ntfy") is None
    assert effective_settings(base, store) == base


def test_group_overrides_every_field_of_the_group(store: SettingsStore) -> None:
    base = make_settings(ntfy_url="https://old", ntfy_topic="t", ntfy_token="old-token", telegram_chat_id="7")
    store.set_group("ntfy", {"url": "https://new", "topic": "n", "token": None})
    s = effective_settings(base, store)
    assert (s.ntfy_url, s.ntfy_topic, s.ntfy_token) == ("https://new", "n", None)
    assert s.telegram_chat_id == "7"


def test_saving_a_group_replaces_the_old_one(store: SettingsStore) -> None:
    store.set_group("telegram", {"bot_token": "1:a", "chat_id": "5"})
    store.set_group("telegram", {"bot_token": "2:b", "chat_id": None})
    assert store.group("telegram") == {"bot_token": "2:b"}


def test_cleared_group_returns_to_the_environment(store: SettingsStore) -> None:
    base = make_settings(telegram_bot_token="env", telegram_chat_id="1")
    store.set_group("telegram", {"bot_token": "web", "chat_id": "2"})
    assert effective_settings(base, store).telegram_bot_token == "web"
    store.clear_group("telegram")
    assert store.group("telegram") is None and effective_settings(base, store) == base


def test_watch_group_types(store: SettingsStore) -> None:
    store.set_group("watch", {"enabled": "0", "interval_minutes": "60"})
    s = effective_settings(make_settings(), store)
    assert s.watch_enabled is False and s.watch_interval_minutes == 60


def test_fast_interval_saved_or_left_to_the_environment(store: SettingsStore) -> None:
    base = make_settings(watch_fast_interval_minutes=7)
    store.set_group("watch", {"enabled": "1", "interval_minutes": "60"})  # saved by an older version
    assert effective_settings(base, store).watch_fast_interval_minutes == 7
    store.set_group("watch", {"enabled": "1", "interval_minutes": "60", "fast_interval_minutes": "10"})
    assert effective_settings(base, store).watch_fast_interval_minutes == 10


def test_settings_survive_reopen(tmp_path: Path) -> None:
    first = SettingsStore(tmp_path / "db.sqlite")
    first.set_group("ntfy", {"url": "https://n", "topic": "t", "token": None})
    first.close()
    second = SettingsStore(tmp_path / "db.sqlite")
    assert second.group("ntfy") == {"url": "https://n", "topic": "t"}
    second.close()


def test_password_is_not_stored_in_clear(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "db.sqlite")
    SettingsAuth(store).set_password(PASSWORD)
    store.close()
    for file in tmp_path.iterdir():
        assert PASSWORD.encode() not in file.read_bytes()


def test_login_wrong_right_and_short_password(auth: SettingsAuth) -> None:
    assert auth.password_set() is False
    with pytest.raises(ValueError):
        auth.set_password("1234567")
    assert auth.password_set() is False
    first = auth.set_password(PASSWORD)
    assert auth.password_set() and auth.valid(first)
    assert auth.login("yanlis-parola") is None
    second = auth.login(PASSWORD)
    assert second and second != first and auth.valid(second) and auth.valid(first)
    assert not auth.valid(None) and not auth.valid("") and not auth.valid("uydurma")


def test_login_without_a_password_is_refused(auth: SettingsAuth) -> None:
    assert auth.login("") is None and auth.login(PASSWORD) is None


def test_second_set_password_is_refused(auth: SettingsAuth) -> None:
    auth.set_password(PASSWORD)
    with pytest.raises(PasswordAlreadySet):
        auth.set_password("baska-parola")
    assert auth.login(PASSWORD)


def test_five_wrong_logins_lock_for_a_minute(auth: SettingsAuth, clock: Clock) -> None:
    auth.set_password(PASSWORD)
    for _ in range(5):
        assert auth.login("yanlis") is None
    with pytest.raises(LoginLocked):
        auth.login(PASSWORD)
    clock.now += 61
    assert auth.login(PASSWORD)
    for _ in range(4):  # a good login starts the count again
        assert auth.login("yanlis") is None
    assert auth.login(PASSWORD)


def test_session_expires_after_12_hours(auth: SettingsAuth, clock: Clock) -> None:
    token = auth.set_password(PASSWORD)
    clock.now += 12 * 3600 - 1
    assert auth.valid(token)
    clock.now += 2
    assert not auth.valid(token)


def test_reset_password_command_drops_sessions(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    store = SettingsStore(tmp_path / "stashnode.db")
    auth = SettingsAuth(store)
    old = auth.set_password(PASSWORD)
    store.set_group("ntfy", {"url": "https://n", "topic": "t"})
    assert settings_store.main(["reset-password"]) == 0
    assert capsys.readouterr().out.strip()
    assert not auth.password_set() and not auth.valid(old)
    assert store.group("ntfy") == {"url": "https://n", "topic": "t"}
    new = auth.set_password("yeni-parola-1")
    assert auth.valid(new) and not auth.valid(old)
    store.close()


def test_unknown_command(capsys) -> None:
    assert settings_store.main([]) == 2


def test_watch_switches_are_kept_apart_from_the_watch_group(store: SettingsStore) -> None:
    assert store.watch_off() == frozenset()
    store.set_watch_platform("x", False)
    store.set_watch_platform("tiktok", False)
    store.set_watch_platform("x", False)
    store.set_group("watch", {"enabled": "1", "interval_minutes": "30"})
    store.clear_group("watch")
    assert store.watch_off() == {"x", "tiktok"}
    store.set_watch_platform("x", True)
    assert store.watch_off() == {"tiktok"}
