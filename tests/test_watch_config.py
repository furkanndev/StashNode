"""Profile watch settings."""

from pathlib import Path

from app.config import Settings, load_settings

WATCH_ENV = (
    "WATCH_ENABLED",
    "WATCH_INTERVAL_MINUTES",
    "WATCH_FAST_INTERVAL_MINUTES",
    "NTFY_URL",
    "NTFY_TOPIC",
    "NTFY_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
)


def test_watch_defaults(monkeypatch) -> None:
    for name in WATCH_ENV:
        monkeypatch.delenv(name, raising=False)
    s = load_settings()
    assert s.watch_enabled is True and s.watch_interval_minutes == 45
    assert s.watch_fast_interval_minutes == 5
    assert s.ntfy_url is None and s.ntfy_topic is None and s.ntfy_token is None
    assert s.telegram_bot_token is None and s.telegram_chat_id is None
    assert s.watch_cookies_dir == s.cookies_dir / "watch"


def test_watch_interval_floor_and_disable(monkeypatch) -> None:
    monkeypatch.setenv("WATCH_INTERVAL_MINUTES", "5")
    monkeypatch.setenv("WATCH_ENABLED", "false")
    monkeypatch.setenv("NTFY_URL", " https://ntfy.sh/ ")
    monkeypatch.setenv("NTFY_TOPIC", "  ")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", " 12345 ")
    s = load_settings()
    assert s.watch_interval_minutes == 15 and s.watch_enabled is False
    assert s.ntfy_url == "https://ntfy.sh"
    assert s.ntfy_topic is None
    assert s.telegram_chat_id == "12345"


def test_fast_interval_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("WATCH_FAST_INTERVAL_MINUTES", "10")
    assert load_settings().watch_fast_interval_minutes == 10
    monkeypatch.setenv("WATCH_FAST_INTERVAL_MINUTES", "1")
    assert load_settings().watch_fast_interval_minutes == 5


def test_ensure_directories_creates_watch_cookie_dir(tmp_path: Path) -> None:
    s = Settings(downloads_dir=tmp_path / "d", config_dir=tmp_path / "c", data_dir=tmp_path / "x")
    s.ensure_directories()
    assert (tmp_path / "c" / "cookies" / "watch").is_dir()
