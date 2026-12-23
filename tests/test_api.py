"""Integration tests for FastAPI endpoints, authentication, and background worker."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.downloader import DownloadResult, MediaDownloadError
from app.main import create_app
from app.version import BUILD, VERSION


class FakeDownloader:
    """Deterministic in-memory fake VideoDownloader for API tests."""

    def __init__(
        self, settings: Settings, *, should_fail: bool = False, title: str | None = "Test Media"
    ) -> None:
        self.settings = settings
        self.title = title
        self.should_fail = should_fail
        self.calls: list[tuple[str, str, int]] = []

    def download(
        self,
        canonical_url: str,
        platform: str,
        job_id: int,
        media_kind: str = "reel",
        target_folder: str | None = None,
    ) -> DownloadResult:
        self.calls.append((canonical_url, platform, job_id))
        if self.should_fail:
            raise MediaDownloadError("Simulated download failure")

        filename = f"2026-12-02_creator_{job_id}.mp4"
        if target_folder:
            target = self.settings.resolve_download_path(f"{target_folder}/{filename}")
            rel = f"{target_folder}/{filename}"
        elif media_kind == "story" and platform == "instagram":
            target = self.settings.platform_dir(platform) / "stories" / filename
            rel = f"{platform}/stories/{filename}"
        else:
            target = self.settings.platform_dir(platform) / filename
            rel = f"{platform}/{filename}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fake-mp4-data")
        return DownloadResult(
            relative_paths=[rel],
            title=self.title,
            author="creator",
        )


def _make_settings(tmp_path: Path, *, api_key: str | None = None) -> Settings:
    return Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        api_key=api_key,
        download_delay_seconds=0.0,
    )


def test_download_async_dedup_and_jobs_endpoints(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    fake_dl = FakeDownloader(settings)
    app = create_app(settings=settings, downloader=fake_dl)  # type: ignore[arg-type]

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["app"] == "StashNode"
        assert (health.json()["version"], health.json()["build"]) == (VERSION, BUILD)
        assert f"v{VERSION} (build {BUILD})" in client.get("/").text
        assert f"<h1>StashNode <small>v{VERSION}</small></h1>" in client.get("/").text
        assert "gallery_dl_version" in health.json()
        assert health.json()["status"] == "ok"
        assert health.json()["auth_enabled"] is False

        home = client.get("/")
        assert home.status_code == 200
        assert "StashNode" in home.text

        docs = client.get("/docs")
        assert docs.status_code == 200
        assert "StashNode" in docs.text
        assert "/icon.png" in docs.text

        for icon_path in ("/icon.png", "/favicon.ico", "/apple-touch-icon.png"):
            icon_res = client.get(icon_path)
            assert icon_res.status_code == 200
            assert icon_res.headers["content-type"].startswith("image/png")
            assert icon_res.content[:4] == b"\x89PNG"

        # Synchronous wait=true verifies end-to-end execution reliably in tests.
        res1 = client.post(
            "/download?wait=true",
            json={"url": "https://www.instagram.com/reel/C8abc/?igsh=xyz"},
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["status"] == "completed"
        assert data1["message"].startswith("İndirildi:")
        assert data1["file_path"] == "instagram/2026-12-02_creator_1.mp4"
        assert (settings.downloads_dir / data1["file_path"]).is_file()

        # Sharing the same reel again with different tracking params is deduplicated.
        res2 = client.post(
            "/download",
            json={"url": "https://instagram.com/reels/C8abc?utm_source=share"},
        )
        assert res2.status_code == 200
        assert res2.json()["status"] == "already_exists"
        assert len(fake_dl.calls) == 1

        # Default fast async endpoint returns 202 immediately for new URLs.
        res3 = client.post(
            "/download",
            json={"url": "https://twitter.com/ornek/status/123456?s=20"},
        )
        assert res3.status_code == 202
        assert res3.json()["status"] == "queued"

        # Dynamic story URL can be re-submitted after completion to fetch new stories.
        res4 = client.post(
            "/download?wait=true",
            json={"url": "https://www.instagram.com/stories/ornek/"},
        )
        assert res4.status_code == 200
        assert res4.json()["status"] == "completed"
        assert res4.json()["file_path"].startswith("instagram/stories/")

        res5 = client.post(
            "/download",
            json={"url": "https://www.instagram.com/stories/ornek/"},
        )
        assert res5.status_code == 202
        assert res5.json()["status"] == "queued"

        jobs_res = client.get("/jobs")
        assert jobs_res.status_code == 200
        assert len(jobs_res.json()) == 4


def test_api_key_protection_and_retry(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, api_key="secret-token-123")
    fake_dl = FakeDownloader(settings, should_fail=True)
    app = create_app(settings=settings, downloader=fake_dl)  # type: ignore[arg-type]

    with TestClient(app) as client:
        # Health stays accessible for Docker HEALTHCHECK.
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["auth_enabled"] is True

        # Unauthorized without token.
        unauth = client.post("/download", json={"url": "https://x.com/a/status/1"})
        assert unauth.status_code == 401

        # Invalid URL rejected cleanly.
        bad_url = client.post(
            "/download",
            headers={"X-API-Key": "secret-token-123"},
            json={"url": "https://youtube.com/watch?v=123"},
        )
        assert bad_url.status_code == 400

        # Failing download records error_message.
        failed = client.post(
            "/download?wait=true",
            headers={"Authorization": "Bearer secret-token-123"},
            json={"url": "https://x.com/a/status/1"},
        )
        assert failed.status_code == 200
        assert failed.json()["status"] == "failed"
        job_id = failed.json()["job_id"]

        # Flip fake downloader to succeed and retry.
        fake_dl.should_fail = False
        retry = client.post(
            f"/jobs/{job_id}/retry",
            headers={"X-API-Key": "secret-token-123"},
        )
        assert retry.status_code == 202
        assert retry.json()["status"] == "queued"

        # Missing job returns 404.
        missing = client.get("/jobs/9999", headers={"X-API-Key": "secret-token-123"})
        assert missing.status_code == 404


def test_tiktok_and_custom_folder_download(tmp_path) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        download_delay_seconds=0.0,
    )
    fake_dl = FakeDownloader(settings)
    app = create_app(settings=settings, downloader=fake_dl)

    with TestClient(app) as client:
        # Invalid traversal folder is rejected.
        bad_folder = client.post(
            "/download",
            json={
                "url": "https://www.tiktok.com/@creator/video/7345678901234567890",
                "folder": "../outside",
            },
        )
        assert bad_folder.status_code == 400

        # Valid TikTok download into custom nested folder.
        resp = client.post(
            "/download?wait=true",
            json={
                "url": "https://www.tiktok.com/@creator/video/7345678901234567890",
                "folder": "medias/tiktok/edits",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "completed"
        assert body["platform"] == "tiktok"
        assert body["target_folder"] == "medias/tiktok/edits"
        assert body["file_path"].startswith("medias/tiktok/edits/")
        assert (settings.downloads_dir / body["file_path"]).is_file()

        # Folders endpoint lists the custom folder.
        folders_resp = client.get("/folders")
        assert folders_resp.status_code == 200
        assert "medias/tiktok/edits" in folders_resp.json()
        assert "tiktok" in folders_resp.json()


def test_home_page_has_web_ui_and_platform_guides(tmp_path: Path) -> None:
    app = create_app(settings=_make_settings(tmp_path))

    with TestClient(app) as client:
        home = client.get("/")

    assert home.status_code == 200
    assert home.headers["content-type"].startswith("text/html")
    for panel in ("web", "iphone", "android"):
        assert f'data-panel="{panel}"' in home.text
    # The address must follow whatever host/port the page was opened on.
    assert "location.origin" in home.text
    assert "18203" not in home.text
    assert "8484" not in home.text


def test_folders_does_not_walk_below_listed_depth(tmp_path: Path) -> None:
    """External disks mounted under downloads can be huge: never scan deeper than what is listed."""
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, downloader=FakeDownloader(settings))  # type: ignore[arg-type]
    (settings.downloads_dir / "Depo" / "b" / "c" / "d" / "e" / "f").mkdir(parents=True)

    # Audit hooks see every directory scan (pathlib keeps its own os.scandir reference).
    # They cannot be removed, so this one is switched off after the request.
    scanned: list[str] = []
    recording = [False]

    def hook(event: str, args: tuple) -> None:
        if recording[0] and event == "os.scandir":
            scanned.append(Path(args[0]).as_posix())

    sys.addaudithook(hook)
    with TestClient(app) as client:
        recording[0] = True
        folders = client.get("/folders").json()
        recording[0] = False

    assert "Depo/b/c/d" in folders
    assert "Depo/b/c/d/e" not in folders
    assert any(p.endswith("Depo/b/c") for p in scanned)
    assert not [p for p in scanned if p.endswith(("Depo/b/c/d", "Depo/b/c/d/e"))]


def test_iphone_guide_shows_shortcut_drawings(tmp_path: Path) -> None:
    app = create_app(settings=_make_settings(tmp_path))

    with TestClient(app) as client:
        home = client.get("/").text
        for name in ("kestirme-normal.png", "kestirme-disk-secmeli.png"):
            assert f'src="/guide/{name}"' in home
            image = client.get(f"/guide/{name}")
            assert image.status_code == 200
            assert image.headers["content-type"] == "image/png"
        assert client.get("/guide/yok.png").status_code == 404


def _make_disk_settings(tmp_path: Path) -> Settings:
    """Extra disks mounted outside the downloads folder, as in the container."""
    (tmp_path / "depo").mkdir()
    (tmp_path / "diskler" / "USB1").mkdir(parents=True)
    return Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        download_delay_seconds=0.0,
        depo_dir=tmp_path / "depo",
        disks_dir=tmp_path / "diskler",
    )


def test_saved_file_on_extra_disk_is_not_downloaded_again(tmp_path: Path) -> None:
    settings = _make_disk_settings(tmp_path)
    fake = FakeDownloader(settings)
    app = create_app(settings=settings, downloader=fake)  # type: ignore[arg-type]
    payload = {"url": "https://x.com/u/status/1", "folder": "Depo"}

    with TestClient(app) as client:
        first = client.post("/download?wait=true", json=payload).json()
        second = client.post("/download?wait=true", json=payload).json()

    assert first["status"] == "completed"
    assert second["status"] == "already_exists"
    assert len(fake.calls) == 1


def test_folders_lists_extra_disks_mounted_outside_downloads(tmp_path: Path) -> None:
    settings = _make_disk_settings(tmp_path)
    (settings.depo_dir / "videolar" / "a" / "b" / "c").mkdir(parents=True)
    # Empty leftover of the old mount layout must not be listed twice or add entries.
    (settings.downloads_dir / "Depo" / "eski").mkdir(parents=True)
    app = create_app(settings=settings, downloader=FakeDownloader(settings))  # type: ignore[arg-type]

    with TestClient(app) as client:
        folders = client.get("/folders").json()

    assert folders.count("Depo") == 1
    assert "Depo/videolar/a/b" in folders
    assert "Depo/videolar/a/b/c" not in folders
    assert "Depo/eski" not in folders
    assert "Diskler/USB1" in folders


def test_home_page_offers_turkish_and_english(tmp_path: Path) -> None:
    app = create_app(settings=_make_settings(tmp_path))
    with TestClient(app) as client:
        home = client.get("/").text
        body = home[home.index("<body") : home.index("<script>")]

        for lang in ("tr", "en"):
            assert f'data-set-lang="{lang}"' in body
        # Every translated element has a counterpart in the other language.
        assert body.count(' lang="tr"') == body.count(' lang="en"') > 60

        for name in ("kestirme-normal-en.png", "kestirme-disk-secmeli-en.png"):
            assert f'src="/guide/{name}"' in body
            assert client.get(f"/guide/{name}").status_code == 200


def test_job_file_is_served_with_api_key(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, api_key="secret")
    app = create_app(settings=settings, downloader=FakeDownloader(settings))  # type: ignore[arg-type]
    auth = {"X-API-Key": "secret"}
    with TestClient(app) as client:
        job = client.post(
            "/download?wait=true", headers=auth, json={"url": "https://www.instagram.com/reel/C8abc/"}
        ).json()
        url = f"/jobs/{job['job_id']}/files/0"

        assert client.get(url).status_code == 401
        res = client.get(url, headers=auth)
        assert res.status_code == 200
        assert res.content == b"fake-mp4-data"
        name = f"2026-12-02_creator_{job['job_id']}.mp4"
        assert res.headers["content-disposition"] == f'attachment; filename="{name}"'

        for missing in (f"/jobs/{job['job_id']}/files/1", f"/jobs/{job['job_id']}/files/-1", "/jobs/999/files/0"):
            assert client.get(missing, headers=auth).status_code == 404

        (settings.downloads_dir / job["file_path"]).unlink()
        assert client.get(url, headers=auth).status_code == 404


@pytest.mark.parametrize(
    ("url", "title", "expected"),
    [
        (
            "https://youtu.be/jNQXAC9IVRw",
            "Günaydın 🙃 [GTA VI]",
            "attachment; filename*=utf-8''G%C3%BCnayd%C4%B1n%20%F0%9F%99%83%20%5BGTA%20VI%5D.mp4",
        ),
        (
            "https://youtu.be/jNQXAC9IVRw",
            ' ..A/B\\C: "D"? <E>|F* ~G‍\u0007. ',
            "attachment; filename*=utf-8''A%20B%20C%20D%20E%20F%20G.mp4",
        ),
        ("https://youtu.be/jNQXAC9IVRw", "CON", 'attachment; filename="_CON.mp4"'),
        ("https://youtu.be/jNQXAC9IVRw", "a" * 119 + "bcd", f'attachment; filename="{"a" * 119}b.mp4"'),
        ("https://youtu.be/jNQXAC9IVRw", "???", None),
        ("https://youtu.be/jNQXAC9IVRw", None, None),
        ("https://www.instagram.com/reel/C8abc/", "a caption", None),
    ],
)
def test_youtube_file_is_sent_under_the_video_title(
    tmp_path: Path, url: str, title: str | None, expected: str | None
) -> None:
    """A browser that ignores the extension's name falls back to this one."""
    settings = _make_settings(tmp_path)
    downloader = FakeDownloader(settings, title=title)
    app = create_app(settings=settings, downloader=downloader)  # type: ignore[arg-type]
    with TestClient(app) as client:
        job = client.post("/download?wait=true", json={"url": url}).json()
        res = client.get(f"/jobs/{job['job_id']}/files/0")

        assert res.status_code == 200
        kept = f'attachment; filename="{Path(job["file_path"]).name}"'
        assert res.headers["content-disposition"] == (expected or kept)


def test_job_reports_progress_only_while_downloading(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    fake = FakeDownloader(settings)
    app = create_app(settings=settings, downloader=fake)  # type: ignore[arg-type]
    with TestClient(app) as client:
        job_id = client.post("/download?wait=true", json={"url": "https://youtu.be/jNQXAC9IVRw"}).json()["job_id"]
        fake.progress = {job_id: 42}
        assert client.get(f"/jobs/{job_id}").json()["progress"] is None

        app.state.repo.mark_downloading(job_id)
        assert client.get(f"/jobs/{job_id}").json()["progress"] == 42


def test_job_file_on_extra_disk_is_served(tmp_path: Path) -> None:
    settings = _make_disk_settings(tmp_path)
    app = create_app(settings=settings, downloader=FakeDownloader(settings))  # type: ignore[arg-type]
    with TestClient(app) as client:
        job = client.post(
            "/download?wait=true", json={"url": "https://www.instagram.com/reel/C8abc/", "folder": "Depo"}
        ).json()
        res = client.get(f"/jobs/{job['job_id']}/files/0")
        assert res.status_code == 200
        assert res.content == b"fake-mp4-data"
