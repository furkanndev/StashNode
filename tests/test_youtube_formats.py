"""What can be saved from a YouTube video besides the video itself."""

from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.downloader import DownloadResult, MediaDownloadError, VideoDownloader
from app.main import create_app
from app.youtube_formats import parse_format, pick_subtitle

VIDEO = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def _settings(tmp_path: Path) -> Settings:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        download_delay_seconds=0.0,
    )
    settings.ensure_directories()
    return settings


def test_known_formats() -> None:
    assert parse_format(None) == parse_format("video") == "video"
    assert parse_format("mp3") == "mp3:192"
    for same in ("mp3:128", "mp3:320", "subtitles:tr", "subtitles:pt-BR", "thumbnail"):
        assert parse_format(same) == same


@pytest.mark.parametrize("bad", ["", "wav", "mp3:999", "subtitles", "subtitles:", "subtitles:.*", "subtitles:../x", "thumbnail:1"])
def test_unknown_formats_are_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_format(bad)


def test_subtitles_written_by_people_come_first() -> None:
    info = {"subtitles": {"en-GB": [], "tr-TR": [], "live_chat": []}, "automatic_captions": {"tr": [], "en": [], "en-orig": [], "de": []}}
    assert pick_subtitle(info, "tr") == "tr-TR"
    assert pick_subtitle(info, "en") == "en-GB"
    assert pick_subtitle(info, "de") == "de"
    assert pick_subtitle(info, "fr") is None
    assert pick_subtitle({"automatic_captions": {"en": [], "en-orig": []}}, "en") == "en-orig"
    assert pick_subtitle({}, "tr") is None


class FakeYoutubeDL:
    """Stands in for yt-dlp: remembers the options and writes the file it was asked for."""

    made: list["FakeYoutubeDL"] = []
    writes = ""
    info: dict = {}

    def __init__(self, params: dict) -> None:
        self.params = params
        FakeYoutubeDL.made.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None

    def extract_info(self, _url: str, download: bool = True, process: bool = True) -> dict:
        info = {"id": "dQw4w9WgXcQ", "title": "Şarkı", "channel": "kanal", "upload_date": "20261202", **self.info}
        return self.process_ie_result(info) if download else info

    def process_ie_result(self, info: dict, download: bool = True) -> dict:
        if self.writes:
            (Path(self.params["outtmpl"]).parent / f"001_dQw4w9WgXcQ{self.writes}").write_bytes(b"x")
        return info


@pytest.fixture
def ytdlp(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", FakeYoutubeDL)
    monkeypatch.setattr(FakeYoutubeDL, "made", [])

    def setup(writes: str, **info) -> None:
        monkeypatch.setattr(FakeYoutubeDL, "writes", writes)
        monkeypatch.setattr(FakeYoutubeDL, "info", info)

    return setup


def _download(settings: Settings, media_format: str) -> DownloadResult:
    return VideoDownloader(settings).download(VIDEO, "youtube", 5, "reel", None, media_format=media_format)


def test_mp3_is_only_the_sound(ytdlp, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    ytdlp(".mp3")
    result = _download(settings, "mp3:320")
    assert result.relative_paths == ["youtube/2026-12-02_kanal_dQw4w9WgXcQ.mp3"]
    assert (settings.downloads_dir / result.relative_paths[0]).read_bytes() == b"x"
    params = FakeYoutubeDL.made[0].params
    assert params["format"] == "ba/b"
    assert params["postprocessors"][0] == {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "320"}
    assert params["noplaylist"] is True


def test_subtitles_are_one_srt_without_the_video(ytdlp, tmp_path: Path) -> None:
    ytdlp(".tr-TR.srt", subtitles={"tr-TR": []}, automatic_captions={"tr": []})
    result = _download(_settings(tmp_path), "subtitles:tr")
    assert result.relative_paths == ["youtube/2026-12-02_kanal_dQw4w9WgXcQ_tr.srt"]
    params = FakeYoutubeDL.made[0].params
    assert params["skip_download"] is True
    assert params["subtitleslangs"] == ["tr\\-TR"]  # a pattern for yt-dlp


def test_a_missing_language_says_which_there_are(ytdlp, tmp_path: Path) -> None:
    ytdlp("", subtitles={"en": [], "de": [], "live_chat": []})
    with pytest.raises(MediaDownloadError, match=r"altyazı yok.*de, en"):
        _download(_settings(tmp_path), "subtitles:tr")


def test_the_cover_is_saved_as_jpg(ytdlp, tmp_path: Path) -> None:
    ytdlp(".jpg")
    result = _download(_settings(tmp_path), "thumbnail")
    assert result.relative_paths == ["youtube/2026-12-02_kanal_dQw4w9WgXcQ.jpg"]
    params = FakeYoutubeDL.made[0].params
    assert params["skip_download"] is True and params["writethumbnail"] is True


class FakeDownloader:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.formats: list[str] = []

    def download(self, _url, platform, job_id, _kind="reel", _folder=None, media_format="video") -> DownloadResult:
        self.formats.append(media_format)
        rel = f"{platform}/{job_id}.bin"
        self.settings.resolve_download_path(rel).write_bytes(b"x")
        return DownloadResult(relative_paths=[rel], title="t", author="a")


def test_each_format_of_a_video_is_its_own_download(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    fake = FakeDownloader(settings)
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        ids = []
        for extra in ({}, {"format": "mp3:192"}, {"format": "thumbnail"}, {"format": "mp3"}):
            answer = client.post("/download?wait=true", json={"url": VIDEO, **extra}).json()
            ids.append(answer["job_id"])
            assert answer["format"] == parse_format(extra.get("format"))
        assert fake.formats == ["video", "mp3:192", "thumbnail"]
        assert len(set(ids)) == 3 and ids[1] == ids[3]
        assert client.get(f"/jobs/{ids[1]}").json()["format"] == "mp3:192"


def test_bad_requests_are_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with TestClient(create_app(settings=settings, downloader=FakeDownloader(settings))) as client:  # type: ignore[arg-type]
        assert client.post("/download", json={"url": VIDEO, "format": "wav"}).status_code == 400
        other = client.post("/download", json={"url": "https://x.com/ornek/status/1", "format": "mp3"})
        assert other.status_code == 400 and "YouTube" in other.json()["detail"]
        assert client.get("/jobs").json() == []


def test_jobs_from_before_the_formats_are_videos(tmp_path: Path) -> None:
    import sqlite3

    from app.db import JobRepository

    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, raw_url TEXT NOT NULL, canonical_url TEXT NOT NULL,"
        " platform TEXT NOT NULL, status TEXT NOT NULL, file_path TEXT, file_paths_json TEXT, title TEXT, author TEXT,"
        " error_message TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT)"
    )
    old.execute("INSERT INTO jobs (raw_url, canonical_url, platform, status, created_at, updated_at) VALUES ('u','u','youtube','queued','n','n')")
    old.commit()
    old.close()
    repo = JobRepository(path)
    assert repo.get_job(1).media_format == "video"
    assert repo.find_reusable_job("u", tmp_path, media_format="mp3:192") is None
    assert repo.find_reusable_job("u", tmp_path)[1].id == 1
    repo.close()


@pytest.fixture
def local_video(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """The real yt-dlp, with a video page that is made up and files that come from this machine."""
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    import yt_dlp

    site = tmp_path / "site"
    site.mkdir()
    (site / "tr.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nMerhaba\n", encoding="utf-8")
    (site / "small.jpg").write_bytes(b"\xff\xd8small")
    (site / "big.jpg").write_bytes(b"\xff\xd8big")

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_args) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    class LocalYoutubeDL(yt_dlp.YoutubeDL):
        def extract_info(self, _url, download=True, process=True, **_kwargs):
            info = {
                "id": "dQw4w9WgXcQ", "title": "Video", "channel": "kanal", "upload_date": "20261202",
                "extractor": "youtube", "extractor_key": "Youtube", "webpage_url": VIDEO,
                "formats": [{"format_id": "1", "url": f"{base}/video.mp4", "ext": "mp4"}],
                "thumbnails": [
                    {"url": f"{base}/small.jpg", "preference": -2},
                    {"url": f"{base}/big.jpg", "preference": -1},
                    {"url": f"{base}/missing.jpg", "preference": 0},
                ],
                "subtitles": {"tr": [{"ext": "vtt", "url": f"{base}/tr.vtt"}, {"ext": "srt", "url": f"{base}/tr.srt"}],
                              "de": [{"ext": "srt", "url": f"{base}/429"}]},
                "automatic_captions": {"tr-en": [{"ext": "srt", "url": f"{base}/none"}]},
            }
            return self.process_ie_result(info, download=download) if process else info

    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", LocalYoutubeDL)
    yield
    server.shutdown()
    server.server_close()


def test_real_ytdlp_saves_only_the_subtitles(local_video, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _download(settings, "subtitles:tr")
    assert result.relative_paths == ["youtube/2026-12-02_kanal_dQw4w9WgXcQ_tr.srt"]
    assert "Merhaba" in (settings.downloads_dir / result.relative_paths[0]).read_text(encoding="utf-8")


def test_real_ytdlp_saves_the_largest_cover_there_is(local_video, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    result = _download(settings, "thumbnail")
    assert result.relative_paths == ["youtube/2026-12-02_kanal_dQw4w9WgXcQ.jpg"]
    assert (settings.downloads_dir / result.relative_paths[0]).read_bytes() == b"\xff\xd8big"


def test_too_many_subtitle_requests_is_not_called_a_login_problem(ytdlp, monkeypatch, tmp_path: Path) -> None:
    import yt_dlp

    ytdlp("", subtitles={"tr": []})

    def refuse(*_args, **_kwargs):
        raise yt_dlp.utils.DownloadError("Unable to download video subtitles for 'tr': HTTP Error 429: Too Many Requests")

    monkeypatch.setattr(FakeYoutubeDL, "process_ie_result", refuse)
    with pytest.raises(MediaDownloadError, match="biraz sonra") as caught:
        _download(_settings(tmp_path), "subtitles:tr")
    assert "cookies" not in str(caught.value)


def test_clients_can_ask_which_formats_there_are(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    with TestClient(create_app(settings=settings, downloader=FakeDownloader(settings))) as client:  # type: ignore[arg-type]
        assert client.get("/health").json()["youtube_formats"] == ["video", "mp3", "subtitles", "thumbnail"]


def test_a_subtitle_file_is_sent_with_its_language(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    fake = FakeDownloader(settings)
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        job = client.post("/download?wait=true", json={"url": VIDEO, "format": "subtitles:tr"}).json()
        sent = client.get(f"/jobs/{job['job_id']}/files/0").headers["content-disposition"]
        assert sent == 'attachment; filename="t.tr.bin"'


def test_a_cover_is_not_sent_under_the_name_of_the_video(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    fake = FakeDownloader(settings)
    with TestClient(create_app(settings=settings, downloader=fake)) as client:  # type: ignore[arg-type]
        job = client.post("/download?wait=true", json={"url": VIDEO, "format": "thumbnail"}).json()
        sent = client.get(f"/jobs/{job['job_id']}/files/0").headers["content-disposition"]
        assert unquote(sent).endswith("t - kapak.bin")
