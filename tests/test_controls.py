"""Pausing, resuming and stopping a download."""

import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.downloader import DownloadResult, JobStopped, VideoDownloader
from app.main import create_app


class HeldDownloader:
    """Stays "downloading" until released, and stops when asked, like the real one."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.released = threading.Event()
        self.stops: set[int] = set()
        self.discarded: list[int] = []
        self.runs: list[int] = []
        self.progress: dict[int, int] = {}

    def request_stop(self, job_id: int) -> None:
        self.stops.add(job_id)

    def allow(self, job_id: int) -> None:
        self.stops.discard(job_id)

    def discard(self, job_id: int) -> None:
        self.discarded.append(job_id)

    def download(self, url, platform, job_id, media_kind="reel", target_folder=None) -> DownloadResult:
        self.runs.append(job_id)
        self.progress[job_id] = 30
        deadline = time.monotonic() + 10
        while not self.released.is_set() and time.monotonic() < deadline:
            if job_id in self.stops:
                raise JobStopped()
            time.sleep(0.01)
        target = self.settings.platform_dir(platform) / f"{job_id}.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"data")
        return DownloadResult(relative_paths=[f"{platform}/{job_id}.mp4"], title="T", author="a")


def _setup(tmp_path: Path) -> tuple[Settings, HeldDownloader]:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        download_delay_seconds=0,
    )
    return settings, HeldDownloader(settings)


def _wait(client: TestClient, job_id: int, wanted: str) -> dict:
    for _ in range(300):
        job = client.get(f"/jobs/{job_id}").json()
        if job["status"] == wanted:
            return job
        time.sleep(0.01)
    raise AssertionError(f"job {job_id} is {job['status']}, not {wanted}")


def _submit(client: TestClient, video: str = "jNQXAC9IVRw") -> int:
    return client.post("/download", json={"url": f"https://youtu.be/{video}"}).json()["job_id"]


def test_pause_and_resume_a_running_download(tmp_path: Path) -> None:
    settings, fake = _setup(tmp_path)
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        job_id = _submit(client)
        _wait(client, job_id, "downloading")

        assert client.post(f"/jobs/{job_id}/pause").status_code == 200
        assert _wait(client, job_id, "paused")["progress"] == 30
        assert fake.discarded == []

        fake.released.set()
        client.post(f"/jobs/{job_id}/resume")
        _wait(client, job_id, "completed")
        assert fake.runs == [job_id, job_id]


def test_cancel_a_running_download(tmp_path: Path) -> None:
    settings, fake = _setup(tmp_path)
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        job_id = _submit(client)
        _wait(client, job_id, "downloading")

        client.post(f"/jobs/{job_id}/cancel")

        assert _wait(client, job_id, "failed")["error_message"] == "İptal edildi."
        assert fake.discarded == [job_id]


def test_a_paused_job_does_not_hold_up_the_queue(tmp_path: Path) -> None:
    settings, fake = _setup(tmp_path)
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        first = _submit(client)
        _wait(client, first, "downloading")
        waiting = _submit(client, "aqz-KE-bpKQ")
        last = _submit(client, "UqdOZmMQfSk")

        client.post(f"/jobs/{waiting}/pause")
        fake.released.set()

        _wait(client, last, "completed")
        assert client.get(f"/jobs/{waiting}").json()["status"] == "paused"
        assert waiting not in fake.runs


def test_asking_for_a_paused_post_again_resumes_it(tmp_path: Path) -> None:
    settings, fake = _setup(tmp_path)
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        job_id = _submit(client)
        _wait(client, job_id, "downloading")
        client.post(f"/jobs/{job_id}/pause")
        _wait(client, job_id, "paused")
        fake.released.set()

        assert _submit(client) == job_id
        _wait(client, job_id, "completed")


def test_controls_leave_a_finished_job_alone(tmp_path: Path) -> None:
    settings, fake = _setup(tmp_path)
    fake.released.set()
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        job_id = _submit(client)
        _wait(client, job_id, "completed")

        for action in ("pause", "resume", "cancel"):
            assert client.post(f"/jobs/{job_id}/{action}").json()["status"] == "completed"
        assert client.post("/jobs/999/pause").status_code == 404
        assert client.post(f"/jobs/{job_id}/erase").status_code == 422


def test_interrupted_download_keeps_its_partial_files(tmp_path: Path, monkeypatch) -> None:
    settings, _ = _setup(tmp_path)
    settings.ensure_directories()
    real = VideoDownloader(settings)
    partial = settings.tmp_dir / "job_7" / "ytdlp" / "video.part"

    def half_way(url, platform, job_tmp_dir, cookie_file):
        partial.parent.mkdir(parents=True)
        partial.write_bytes(b"half")
        event = {"status": "downloading", "downloaded_bytes": 1, "total_bytes": 4, "info_dict": {}}
        real._note_progress(event)
        real.request_stop(7)
        real._note_progress(event)
        raise AssertionError("the hook should have stopped the download")

    monkeypatch.setattr(real, "_download_with_yt_dlp", half_way)
    try:
        real.download("https://www.youtube.com/watch?v=jNQXAC9IVRw", "youtube", 7)
    except JobStopped:
        pass
    else:
        raise AssertionError("expected JobStopped")

    assert partial.read_bytes() == b"half"
    assert real.progress == {7: 25}

    real.discard(7)
    assert not (settings.tmp_dir / "job_7").exists()
    assert real.progress == {}
