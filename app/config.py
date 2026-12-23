"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_float(raw: str | None, default: float, minimum: float = 0.0) -> float:
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    return max(minimum, value)


def _parse_text(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    return raw.strip()


def _parse_int(raw: str | None, default: int, minimum: int = 0) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    return max(minimum, value)


MIN_WATCH_INTERVAL = 15
MIN_WATCH_FAST_INTERVAL = 5


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration for StashNode."""

    downloads_dir: Path
    config_dir: Path
    data_dir: Path
    api_key: str | None = None
    download_delay_seconds: float = 2.0
    max_video_height: int = 0
    transcode_if_needed: bool = True
    log_level: str = "INFO"
    depo_dir: Path | None = None
    disks_dir: Path | None = None
    watch_enabled: bool = True
    watch_interval_minutes: int = 45
    watch_fast_interval_minutes: int = 5  # X and YouTube
    ntfy_url: str | None = None
    ntfy_topic: str | None = None
    ntfy_token: str | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    @property
    def cookies_dir(self) -> Path:
        return self.config_dir / "cookies"

    @property
    def watch_cookies_dir(self) -> Path:
        """Cookies used only by profile watch; downloads never read them."""
        return self.cookies_dir / "watch"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "stashnode.db"

    @property
    def gallery_dl_cache_path(self) -> Path:
        return self.data_dir / "gallery-dl-cache.sqlite3"

    def platform_dir(self, platform: str) -> Path:
        return self.downloads_dir / platform

    def extra_disk_roots(self) -> dict[str, Path]:
        """Folder names that live on separately mounted disks, for the mounts present."""
        roots = {"Depo": self.depo_dir, "Diskler": self.disks_dir}
        return {name: path for name, path in roots.items() if path is not None and path.is_dir()}

    def resolve_download_path(self, relative: str) -> Path:
        """Real location of a path given relative to the downloads folder."""
        first, _, rest = relative.partition("/")
        root = self.extra_disk_roots().get(first)
        return root / rest if root is not None else self.downloads_dir / relative

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        for directory in (
            self.platform_dir("instagram"),
            self.platform_dir("instagram") / "stories",
            self.platform_dir("x"),
            self.platform_dir("tiktok"),
            self.platform_dir("facebook"),
            self.platform_dir("youtube"),
            self.cookies_dir,
            self.watch_cookies_dir,
            self.tmp_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    """Build Settings from process environment variables."""
    raw_api_key = os.getenv("API_KEY", "").strip()
    return Settings(
        downloads_dir=Path(os.getenv("DOWNLOADS_DIR", "/app/downloads")),
        config_dir=Path(os.getenv("CONFIG_DIR", "/app/config")),
        data_dir=Path(os.getenv("DATA_DIR", "/app/data")),
        depo_dir=Path(os.getenv("DEPO_DIR", "/app/depo")),
        disks_dir=Path(os.getenv("DISKS_DIR", "/app/diskler")),
        api_key=raw_api_key or None,
        download_delay_seconds=_parse_float(os.getenv("DOWNLOAD_DELAY_SECONDS"), 2.0, minimum=0.0),
        max_video_height=_parse_int(os.getenv("MAX_VIDEO_HEIGHT"), 0, minimum=0),
        transcode_if_needed=_parse_bool(os.getenv("TRANSCODE_IF_NEEDED"), True),
        log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
        watch_enabled=_parse_bool(os.getenv("WATCH_ENABLED"), True),
        watch_interval_minutes=_parse_int(os.getenv("WATCH_INTERVAL_MINUTES"), 45, minimum=MIN_WATCH_INTERVAL),
        watch_fast_interval_minutes=_parse_int(
            os.getenv("WATCH_FAST_INTERVAL_MINUTES"), 5, minimum=MIN_WATCH_FAST_INTERVAL
        ),
        ntfy_url=(_parse_text(os.getenv("NTFY_URL")) or "").rstrip("/") or None,
        ntfy_topic=_parse_text(os.getenv("NTFY_TOPIC")),
        ntfy_token=_parse_text(os.getenv("NTFY_TOKEN")),
        telegram_bot_token=_parse_text(os.getenv("TELEGRAM_BOT_TOKEN")),
        telegram_chat_id=_parse_text(os.getenv("TELEGRAM_CHAT_ID")),
    )
