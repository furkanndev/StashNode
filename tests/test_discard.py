"""Temporary downloads: the server's copy goes once the client has the file."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.downloader import DownloadResult
from app.main import create_app
from tests.test_api import FakeDownloader, _make_settings

REEL = "https://www.instagram.com/reel/C8abc/"
STORY = "https://www.instagram.com/stories/ana/"  # fetched anew every time


def _client(tmp_path: Path, downloader_class=FakeDownloader):
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, downloader=downloader_class(settings))
    return settings, TestClient(app)


def _download(client: TestClient, url: str = REEL, **extra) -> dict:
    return client.post("/download?wait=true", json={"url": url, **extra}).json()


def test_temporary_download_is_removed_with_its_record(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        job = _download(client, temporary=True)
        file = settings.downloads_dir / job["file_path"]
        assert file.is_file()

        assert client.post(f"/jobs/{job['job_id']}/discard").json() == {"deleted": True}
        assert not file.exists()
        assert client.get(f"/jobs/{job['job_id']}").status_code == 404


def test_ordinary_download_is_never_removed(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        job = _download(client)
        assert client.post(f"/jobs/{job['job_id']}/discard").json() == {"deleted": False}
        # Already on the server: asking for it temporarily does not make it disposable.
        again = _download(client, temporary=True)
        assert again["job_id"] == job["job_id"]
        assert client.post(f"/jobs/{job['job_id']}/discard").json() == {"deleted": False}
        assert (settings.downloads_dir / job["file_path"]).is_file()


def test_ordinary_request_keeps_a_temporary_download(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        job = _download(client, temporary=True)
        _download(client)  # the Shortcut or the web page wants it too
        assert client.post(f"/jobs/{job['job_id']}/discard").json() == {"deleted": False}
        assert (settings.downloads_dir / job["file_path"]).is_file()


class _SameName(FakeDownloader):
    """Every download lands on one file name, as a story fetched twice does."""

    def download(self, canonical_url, platform, job_id, media_kind="reel", target_folder=None):
        target = self.settings.platform_dir(platform) / "same.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fake-mp4-data")
        return DownloadResult(relative_paths=[f"{platform}/same.mp4"], title="t", author="a")


def test_file_that_another_record_names_stays(tmp_path: Path) -> None:
    settings, client = _client(tmp_path, _SameName)
    with client:
        kept = _download(client, STORY)
        temporary = _download(client, STORY, temporary=True)
        assert temporary["job_id"] != kept["job_id"]
        assert client.post(f"/jobs/{temporary['job_id']}/discard").json() == {"deleted": True}
        assert (settings.downloads_dir / kept["file_path"]).is_file()
        assert client.get(f"/jobs/{kept['job_id']}").status_code == 200


def test_unknown_job(tmp_path: Path) -> None:
    _, client = _client(tmp_path)
    with client:
        assert client.post("/jobs/99/discard").status_code == 404
