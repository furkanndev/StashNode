"""Tests for hybrid downloader (yt-dlp + gallery-dl), image/video prep, and atomic saves."""

import json
import logging
import os
import subprocess
import urllib.request
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import gallery_dl.dt
import pytest

from app import downloader
from app.config import Settings
from app.downloader import (
    output_folder,
    MediaDownloadError,
    VideoDownloader,
    _collect_ytdlp_entries,
    _prepare_ios_mp4,
    _prepare_media_file,
    _resolve_share_url_if_needed,
    find_cookie_file,
    get_cookie_status,
)


def test_cookie_detection_ignores_empty_files(tmp_path: Path) -> None:
    cookies_dir = tmp_path / "cookies"
    cookies_dir.mkdir()

    empty_ig = cookies_dir / "instagram.txt"
    empty_ig.write_text("", encoding="utf-8")
    assert find_cookie_file("instagram", cookies_dir) is None

    empty_ig.write_text("# Netscape HTTP Cookie File\nsessionid=abc", encoding="utf-8")
    assert find_cookie_file("instagram", cookies_dir) == empty_ig
    assert get_cookie_status(cookies_dir) == {"instagram": True, "x": False, "tiktok": False, "facebook": False, "youtube": False}


@pytest.mark.parametrize(
    ("streams", "expected_args"),
    [
        (
            [
                {"codec_type": "video", "codec_name": "h264", "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            ["-c", "copy"],
        ),
        (
            [
                {"codec_type": "video", "codec_name": "h264", "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "opus"},
            ],
            ["-c:v", "copy", "-c:a", "aac"],
        ),
        (
            [
                {"codec_type": "video", "codec_name": "vp9", "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "opus"},
            ],
            ["-c:v", "libx264", "-c:a", "aac"],
        ),
        (
            [{"codec_type": "video", "codec_name": "av1", "pix_fmt": "yuv420p"}],
            ["-c:v", "libx264"],
        ),
    ],
)
def test_prepare_ios_mp4_selects_optimal_ffmpeg_flags(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    streams: list[dict[str, str]],
    expected_args: list[str],
) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs) -> SimpleNamespace:
        calls.append(cmd)
        if cmd[0] == "ffprobe":
            return SimpleNamespace(stdout=json.dumps({"streams": streams}), stderr="")
        Path(cmd[-1]).write_bytes(b"prepared-mp4")
        return SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    src = tmp_path / "raw.webm"
    src.write_bytes(b"raw")
    dst = tmp_path / "out.mp4"

    _prepare_ios_mp4(src, dst, transcode_if_needed=True)

    assert len(calls) == 2
    ffmpeg_cmd = calls[1]
    assert "-movflags" in ffmpeg_cmd
    assert "+faststart" in ffmpeg_cmd
    for token in expected_args:
        assert token in ffmpeg_cmd
    if len(streams) == 1:
        assert "-c:a" not in ffmpeg_cmd


def test_prepare_media_file_handles_images_and_webp_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    jfif = tmp_path / "photo.jfif"
    jfif.write_bytes(b"\xff\xd8\xff\xe0fakejpeg")
    out_jfif = _prepare_media_file(jfif, tmp_path / "prep_jfif", transcode_if_needed=True)
    assert out_jfif.suffix == ".jpg"
    assert out_jfif.read_bytes().startswith(b"\xff\xd8\xff")

    webp = tmp_path / "slide.webp"
    webp.write_bytes(b"RIFFwebp")
    monkeypatch.setattr("app.downloader._convert_image_to_jpg", lambda src, dst: dst.write_bytes(b"jpg") or True)
    out_webp = _prepare_media_file(webp, tmp_path / "prep_webp", transcode_if_needed=True)
    assert out_webp.suffix == ".jpg"

    monkeypatch.setattr("app.downloader._convert_image_to_jpg", lambda src, dst: False)
    out_webp_fb = _prepare_media_file(webp, tmp_path / "prep_webp_fb", transcode_if_needed=True)
    assert out_webp_fb.suffix == ".webp"


def test_video_downloader_ytdlp_atomic_install_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()
    cookie_file = settings.cookies_dir / "instagram.txt"
    cookie_file.write_text("# cookie", encoding="utf-8")

    captured_opts: dict = {}

    class FakeYoutubeDL:
        def __init__(self, opts: dict) -> None:
            captured_opts.update(opts)
            assert Path(opts["cookiefile"]).is_file()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def extract_info(self, _url: str, download: bool = True) -> dict:
            assert download is True
            yt_dir = settings.tmp_dir / "job_7" / "ytdlp"
            file_1 = yt_dir / "001_C8abc.mp4"
            file_1.write_bytes(b"video-1")
            return {
                "id": "C8abc",
                "title": "Test Reel",
                "uploader_id": "@creator",
                "upload_date": "20261202",
                "requested_downloads": [{"filepath": str(file_1)}],
            }

    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", FakeYoutubeDL)
    monkeypatch.setattr(
        "app.downloader._prepare_ios_mp4",
        lambda src, dst, transcode_if_needed: dst.write_bytes(src.read_bytes()),
    )

    dl = VideoDownloader(settings)
    result = dl.download("https://www.instagram.com/reel/C8abc/", "instagram", job_id=7, media_kind="reel")

    # yt-dlp rewrites its cookie file: it works on a copy, gone afterwards.
    assert captured_opts["cookiefile"] == str(settings.tmp_dir / "job_7" / "instagram.txt")
    assert not Path(captured_opts["cookiefile"]).exists()
    assert cookie_file.read_text(encoding="utf-8") == "# cookie"
    assert result.author == "creator"
    assert result.title == "Test Reel"
    assert result.relative_paths == ["instagram/2026-12-02_creator_C8abc.mp4"]
    assert (settings.downloads_dir / result.relative_paths[0]).is_file()
    assert not (settings.tmp_dir / "job_7").exists()


def test_gallery_dl_mixed_carousel_and_stories(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()
    (settings.cookies_dir / "instagram.txt").write_text("# cookie", encoding="utf-8")

    class FakeExtractor:
        category = "instagram"
        subcategory = "post"

    class FakeDownloadJob:
        def __init__(self, extr, collected):
            self.extr = extr
            self.collected = collected

        def run(self) -> int:
            gdl_dir = settings.tmp_dir / "job_9" / "gdl"
            gdl_dir.mkdir(parents=True, exist_ok=True)
            img = gdl_dir / "1.jpg"
            vid = gdl_dir / "2.mp4"
            img.write_bytes(b"jpg-bytes")
            vid.write_bytes(b"mp4-bytes")
            self.collected.append(
                (
                    img,
                    {
                        "username": "ornek",
                        "media_id": 1001,
                        "post_shortcode": "C8mixed",
                        "description": "Mixed carousel",
                        "date": datetime(2026, 12, 2, 10, 0),
                    },
                )
            )
            self.collected.append(
                (
                    vid,
                    {
                        "username": "ornek",
                        "media_id": 1002,
                        "post_shortcode": "C8mixed",
                        "description": "Mixed carousel",
                        "date": gallery_dl.dt.NONE,
                    },
                )
            )
            return 0

    monkeypatch.setattr("app.downloader.gallery_dl.extractor.find", lambda _url: FakeExtractor())
    monkeypatch.setattr("app.downloader._StashDownloadJob", FakeDownloadJob)
    monkeypatch.setattr(
        "app.downloader._prepare_ios_mp4",
        lambda src, dst, transcode_if_needed: dst.write_bytes(src.read_bytes()),
    )

    dl = VideoDownloader(settings)
    result = dl.download("https://www.instagram.com/p/C8mixed/", "instagram", job_id=9, media_kind="post")

    assert len(result.relative_paths) == 2
    assert result.relative_paths[0] == "instagram/2026-12-02_ornek_1001.jpg"
    assert result.relative_paths[1].endswith("_ornek_1002.mp4")
    assert not result.relative_paths[1].startswith("instagram/0001-")
    for rel in result.relative_paths:
        assert (settings.downloads_dir / rel).is_file()

    # Story routing places files under instagram/stories/ without _1/_2 drift.
    FakeExtractor.subcategory = "stories"

    class FakeStoryJob(FakeDownloadJob):
        def run(self) -> int:
            gdl_dir = settings.tmp_dir / "job_10" / "gdl"
            gdl_dir.mkdir(parents=True, exist_ok=True)
            s_img = gdl_dir / "story.jpg"
            s_img.write_bytes(b"story-jpg")
            self.collected.append(
                (
                    s_img,
                    {
                        "username": "ornek",
                        "media_id": 9001,
                        "date": datetime(2026, 12, 2, 11, 0),
                    },
                )
            )
            return 0

    monkeypatch.setattr("app.downloader._StashDownloadJob", FakeStoryJob)
    story_res = dl.download("https://www.instagram.com/stories/ornek/", "instagram", job_id=10, media_kind="story")
    assert story_res.relative_paths == ["instagram/stories/2026-12-02_ornek_9001.jpg"]
    assert (settings.downloads_dir / story_res.relative_paths[0]).is_file()


def test_x_multi_photo_and_ytdlp_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()

    class FakeTwitterExtractor:
        category = "twitter"
        subcategory = "tweet"

    class FakeTweetPhotosJob:
        def __init__(self, extr, collected):
            self.collected = collected

        def run(self) -> int:
            gdl_dir = settings.tmp_dir / "job_11" / "gdl"
            gdl_dir.mkdir(parents=True, exist_ok=True)
            p1 = gdl_dir / "1.jpg"
            p2 = gdl_dir / "2.jpg"
            p1.write_bytes(b"p1")
            p2.write_bytes(b"p2")
            meta = {
                "author": {"name": "ORNEK", "nick": "ORNEK HQ"},
                "tweet_id": 1863524190,
                "content": "Two Mars photos",
                "date": datetime(2026, 12, 2, 12, 0),
            }
            self.collected.append((p1, dict(meta)))
            self.collected.append((p2, dict(meta)))
            return 0

    monkeypatch.setattr("app.downloader.gallery_dl.extractor.find", lambda _url: FakeTwitterExtractor())
    monkeypatch.setattr("app.downloader._StashDownloadJob", FakeTweetPhotosJob)

    dl = VideoDownloader(settings)
    res = dl.download("https://x.com/ORNEK/status/1863524190", "x", job_id=11, media_kind="post")
    assert res.author == "ORNEK"
    assert res.title == "Two Mars photos"
    assert res.relative_paths == [
        "x/2026-12-02_ORNEK_1863524190_1.jpg",
        "x/2026-12-02_ORNEK_1863524190_2.jpg",
    ]

    # When gallery-dl fails on an X video tweet, yt-dlp fallback rescues it.
    class FailingTweetJob:
        def __init__(self, extr, collected):
            pass

        def run(self) -> int:
            return 4

    class FallbackYoutubeDL:
        def __init__(self, _opts: dict) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def extract_info(self, _url: str, download: bool = True) -> dict:
            yt_dir = settings.tmp_dir / "job_12" / "ytdlp"
            vid = yt_dir / "001_1863524190.mp4"
            vid.write_bytes(b"fallback-vid")
            return {
                "id": "1863524190",
                "uploader_id": "ORNEK",
                "upload_date": "20261202",
                "requested_downloads": [{"filepath": str(vid)}],
            }

    monkeypatch.setattr("app.downloader._StashDownloadJob", FailingTweetJob)
    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", FallbackYoutubeDL)
    monkeypatch.setattr(
        "app.downloader._prepare_ios_mp4",
        lambda src, dst, transcode_if_needed: dst.write_bytes(src.read_bytes()),
    )

    fb_res = dl.download("https://x.com/ORNEK/status/1863524190", "x", job_id=12, media_kind="post")
    assert fb_res.relative_paths == ["x/2026-12-02_ORNEK_1863524190.mp4"]


def test_empty_story_skips_ytdlp_fallback_and_auth_errors_point_to_cookies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()

    class FakeStoryExtractor:
        category = "instagram"
        subcategory = "stories"

    class EmptyStoryJob:
        def __init__(self, extr, collected):
            pass

        def run(self) -> int:
            return 0

    def forbid_ytdlp(_opts):
        raise AssertionError("yt-dlp fallback must not run for empty IG stories")

    monkeypatch.setattr("app.downloader.gallery_dl.extractor.find", lambda _url: FakeStoryExtractor())
    monkeypatch.setattr("app.downloader._StashDownloadJob", EmptyStoryJob)
    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", forbid_ytdlp)

    dl = VideoDownloader(settings)
    with pytest.raises(MediaDownloadError, match="Aktif hikaye bulunamadı"):
        dl.download("https://www.instagram.com/stories/ornek/", "instagram", job_id=13, media_kind="story")

    class AuthFailStoryJob:
        def __init__(self, extr, collected):
            pass

        def run(self) -> int:
            return 16

    monkeypatch.setattr("app.downloader._StashDownloadJob", AuthFailStoryJob)
    with pytest.raises(MediaDownloadError, match="config/cookies/instagram.txt"):
        dl.download("https://www.instagram.com/stories/ornek/", "instagram", job_id=14, media_kind="story")


def test_logged_out_story_answer_points_to_cookies(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Instagram answers a story asked for without a session with "Unauthorized logged out query."."""
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()

    class FakeHighlightExtractor:
        category = "instagram"
        subcategory = "highlights"

    class LoggedOutJob:
        def __init__(self, extr, collected):
            pass

        def run(self) -> int:
            logging.getLogger("instagram").error('"Unauthorized logged out query."')
            return 4

    monkeypatch.setattr("app.downloader.gallery_dl.extractor.find", lambda _url: FakeHighlightExtractor())
    monkeypatch.setattr("app.downloader._StashDownloadJob", LoggedOutJob)

    dl = VideoDownloader(settings)
    with pytest.raises(MediaDownloadError, match="config/cookies/instagram.txt"):
        dl.download(
            "https://www.instagram.com/stories/highlights/17000000000000009/",
            "instagram",
            job_id=15,
            media_kind="story",
        )


def test_video_downloader_translates_login_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import yt_dlp

    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()

    class FailingYoutubeDL:
        def __init__(self, _opts: dict) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def extract_info(self, _url: str, download: bool = True) -> dict:
            raise yt_dlp.utils.DownloadError("HTTP Error 401: Login required")

    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", FailingYoutubeDL)

    dl = VideoDownloader(settings)
    with pytest.raises(MediaDownloadError, match="config/cookies/instagram.txt"):
        dl.download("https://www.instagram.com/reel/ABC/", "instagram", job_id=1, media_kind="reel")
    assert not (settings.tmp_dir / "job_1").exists()


def test_resolve_share_url_follows_redirect_and_unwraps_login_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponse:
        def __init__(self, url: str) -> None:
            self._url = url

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def geturl(self) -> str:
            return self._url

    class FakeOpener:
        def __init__(self, url: str) -> None:
            self._url = url

        def open(self, _req, timeout=10):
            return FakeResponse(self._url)

    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_h: FakeOpener("https://www.instagram.com/reel/C8resolved/?igsh=abc"),
    )
    resolved, kind = _resolve_share_url_if_needed(
        "https://www.instagram.com/share/reel/BA123456/",
        "instagram",
    )
    assert resolved == "https://www.instagram.com/reel/C8resolved/"
    assert kind == "reel"

    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda *_h: FakeOpener(
            "https://www.instagram.com/accounts/login/?next=https%3A%2F%2Fwww.instagram.com%2Fp%2FC8post99%2F%3Figsh%3D1"
        ),
    )
    resolved_post, kind_post = _resolve_share_url_if_needed(
        "https://www.instagram.com/share/BA987654/",
        "instagram",
    )
    assert resolved_post == "https://www.instagram.com/p/C8post99/"
    assert kind_post == "post"


def test_instagram_cookieless_embed_carousel_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()

    payload = {
        "context": {},
        "gql_data": {
            "shortcode_media": {
                "id": "4000000000000000013",
                "owner": {"username": "ayse"},
                "taken_at_timestamp": 1733155200,
                "edge_media_to_caption": {"edges": [{"node": {"text": "Test caption"}}]},
                "edge_sidecar_to_children": {
                    "edges": [
                        {
                            "node": {
                                "id": "111",
                                "is_video": False,
                                "display_url": "https://cdn.example.com/slide1.jpg",
                            }
                        },
                        {
                            "node": {
                                "id": "222",
                                "is_video": False,
                                "display_url": "https://cdn.example.com/slide2.jpg",
                            }
                        },
                    ]
                },
            }
        },
    }
    embed_html = f'<html><script>{{"contextJSON":{json.dumps(json.dumps(payload))}}}</script></html>'

    class FakeBytesResp:
        def __init__(self, data: bytes) -> None:
            self._data = data
            self._pos = 0

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def read(self, n: int = -1) -> bytes:
            if n < 0:
                chunk = self._data[self._pos :]
                self._pos = len(self._data)
                return chunk
            chunk = self._data[self._pos : self._pos + n]
            self._pos += len(chunk)
            return chunk

    def fake_urlopen(req, timeout=15):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if "/embed/captioned/" in url:
            return FakeBytesResp(embed_html.encode("utf-8"))
        return FakeBytesResp(b"fake-jpeg-bytes")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    dl = VideoDownloader(settings)
    res = dl.download("https://www.instagram.com/p/C8photo-_2q/", "instagram", job_id=21, media_kind="post")

    assert res.author == "ayse"
    assert res.title == "Test caption"
    assert res.relative_paths == [
        "instagram/2024-12-02_ayse_111.jpg",
        "instagram/2024-12-02_ayse_222.jpg",
    ]
    for rel in res.relative_paths:
        assert (settings.downloads_dir / rel).is_file()


def test_instagram_embed_html_fallback_when_context_json_null(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()

    embed_html = (
        '<html><span class="UsernameText">ayse.k</span>'
        '<img class="EmbeddedMediaImage" src="https://cdn.example.com/p1.jpg?a=1&amp;b=2">'
        '<script>{"contextJSON":null}</script></html>'
    )

    class FakeBytesResp:
        def __init__(self, data: bytes) -> None:
            self._data = data
            self._pos = 0

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def read(self, n: int = -1) -> bytes:
            if n < 0:
                chunk = self._data[self._pos :]
                self._pos = len(self._data)
                return chunk
            chunk = self._data[self._pos : self._pos + n]
            self._pos += len(chunk)
            return chunk

    seen_urls: list[str] = []

    def fake_urlopen(req, timeout=15):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        seen_urls.append(url)
        if "/embed/captioned/" in url:
            return FakeBytesResp(embed_html.encode("utf-8"))
        return FakeBytesResp(b"fake-single-jpg")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    dl = VideoDownloader(settings)
    res = dl.download("https://www.instagram.com/p/C8photo-_1-/", "instagram", job_id=22, media_kind="post")

    assert res.author == "ayse.k"
    assert res.relative_paths[0].endswith("_ayse.k_C8photo-_1.jpg")
    assert "https://cdn.example.com/p1.jpg?a=1&b=2" in seen_urls
    assert (settings.downloads_dir / res.relative_paths[0]).is_file()



@pytest.mark.parametrize("gif_fails", [False, True])
def test_x_animated_gif_is_saved_as_gif_and_normal_video_stays_mp4(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, gif_fails: bool
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
    )
    settings.ensure_directories()

    class FakeExtractor:
        category = "twitter"
        subcategory = "tweet"

    class FakeDownloadJob:
        def __init__(self, extr, collected):
            self.collected = collected

        def run(self) -> int:
            gdl_dir = settings.tmp_dir / "job_11" / "gdl"
            for media_id, media_type in ((1, "animated_gif"), (2, "video")):
                path = gdl_dir / f"{media_id}.mp4"
                path.write_bytes(b"mp4-bytes")
                meta = {"author": {"name": "ornek"}, "media_id": media_id, "type": media_type}
                self.collected.append((path, {**meta, "date": datetime(2026, 12, 2)}))
            return 0

    def fake_run(cmd: list[str], **_kwargs) -> SimpleNamespace:
        if cmd[0] == "ffprobe":
            streams = [{"codec_type": "video", "codec_name": "h264", "pix_fmt": "yuv420p"}]
            return SimpleNamespace(stdout=json.dumps({"streams": streams}), stderr="")
        out = Path(cmd[-1])
        if out.suffix == ".gif" and gif_fails:
            out.write_bytes(b"partial")
            raise subprocess.CalledProcessError(1, cmd, stderr="boom")
        out.write_bytes(b"converted")
        return SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr("app.downloader.gallery_dl.extractor.find", lambda _url: FakeExtractor())
    monkeypatch.setattr("app.downloader._StashDownloadJob", FakeDownloadJob)
    monkeypatch.setattr(subprocess, "run", fake_run)

    result = VideoDownloader(settings).download("https://x.com/ornek/status/99", "x", job_id=11, media_kind="post")

    gif_ext = "mp4" if gif_fails else "gif"
    assert result.relative_paths == [f"x/2026-12-02_ornek_1.{gif_ext}", "x/2026-12-02_ornek_2.mp4"]
    for rel in result.relative_paths:
        assert (settings.downloads_dir / rel).is_file()


def test_x_gif_from_ytdlp_fallback_is_flagged_by_tweet_video_url(tmp_path: Path) -> None:
    gif_file = tmp_path / "001_1.mp4"
    video_file = tmp_path / "002_2.mp4"
    gif_file.write_bytes(b"gif")
    video_file.write_bytes(b"video")
    info = {
        "entries": [
            {"url": "https://video.twimg.com/tweet_video/abc.mp4", "requested_downloads": [{"filepath": str(gif_file)}]},
            {"url": "https://video.twimg.com/ext_tw_video/2/pu/vid/a.mp4", "requested_downloads": [{"filepath": str(video_file)}]},
        ]
    }

    items = _collect_ytdlp_entries(info, tmp_path)

    assert [item.animated_gif for item in items] == [True, False]


@pytest.mark.parametrize(
    ("target_folder", "platform", "kind", "expected"),
    [
        (None, "x", "post", "x"),
        (None, "instagram", "story", "instagram/stories"),
        # Disk roots keep the same layout as the main disk.
        ("Depo", "x", "post", "Depo/x"),
        ("Depo", "instagram", "reel", "Depo/instagram"),
        ("Depo", "instagram", "story", "Depo/instagram/stories"),
        ("Diskler/USB1", "tiktok", "reel", "Diskler/USB1/tiktok"),
        # An explicit subfolder is used exactly as typed.
        ("Depo/videolar", "x", "post", "Depo/videolar"),
        ("Diskler/USB1/videolar", "instagram", "story", "Diskler/USB1/videolar"),
        ("medias", "x", "post", "medias"),
        ("Diskler", "x", "post", "Diskler"),
    ],
)
def test_output_folder_keeps_platform_layout_on_disk_roots(
    target_folder: str | None, platform: str, kind: str, expected: str
) -> None:
    assert output_folder(target_folder, platform, kind) == expected


@pytest.mark.parametrize(
    ("rel", "root", "rest"),
    [
        ("Depo/x/a.jpg", "depo", "x/a.jpg"),
        ("Diskler/USB1/tiktok/a.mp4", "diskler", "USB1/tiktok/a.mp4"),
        ("instagram/a.jpg", "downloads", "instagram/a.jpg"),
        ("Depolama/a.jpg", "downloads", "Depolama/a.jpg"),
    ],
)
def test_extra_disk_paths_resolve_outside_downloads(
    tmp_path: Path, rel: str, root: str, rest: str
) -> None:
    (tmp_path / "depo").mkdir()
    (tmp_path / "diskler").mkdir()
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        depo_dir=tmp_path / "depo",
        disks_dir=tmp_path / "diskler",
    )

    assert settings.resolve_download_path(rel) == tmp_path / root / rest


def test_unmounted_extra_disk_stays_under_downloads(tmp_path: Path) -> None:
    """Without the mount, writing to the container's own filesystem would lose files."""
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        depo_dir=tmp_path / "depo",
    )

    assert settings.resolve_download_path("Depo/x/a.jpg") == tmp_path / "downloads" / "Depo/x/a.jpg"


def test_download_writes_to_extra_disk_outside_downloads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "depo").mkdir()
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        depo_dir=tmp_path / "depo",
    )
    settings.ensure_directories()

    class FakeYoutubeDL:
        def __init__(self, _opts: dict) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def extract_info(self, _url: str, download: bool = True) -> dict:
            video = settings.tmp_dir / "job_8" / "ytdlp" / "001_C8abc.mp4"
            video.write_bytes(b"video")
            return {
                "id": "C8abc",
                "uploader_id": "@creator",
                "upload_date": "20261202",
                "requested_downloads": [{"filepath": str(video)}],
            }

    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", FakeYoutubeDL)
    monkeypatch.setattr(
        "app.downloader._prepare_ios_mp4",
        lambda src, dst, transcode_if_needed: dst.write_bytes(src.read_bytes()),
    )

    result = VideoDownloader(settings).download(
        "https://www.instagram.com/reel/C8abc/",
        "instagram",
        job_id=8,
        media_kind="reel",
        target_folder="Depo",
    )

    rel = "Depo/instagram/2026-12-02_creator_C8abc.mp4"
    assert result.relative_paths == [rel]
    assert (tmp_path / "depo" / "instagram" / "2026-12-02_creator_C8abc.mp4").is_file()
    assert not (settings.downloads_dir / "Depo").exists()


class _RedirectOpener:
    def __init__(self, final_url: str) -> None:
        self.final_url = final_url

    def open(self, _req, timeout=None):
        final_url = self.final_url

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def geturl(self):
                return final_url

        return _Resp()


@pytest.mark.parametrize(
    "final_url",
    [
        "https://www.facebook.com/reel/555?rdid=x",
        "https://www.facebook.com/login/?next=https%3A%2F%2Fwww.facebook.com%2Freel%2F555%2F",
    ],
)
def test_facebook_share_link_is_resolved(monkeypatch: pytest.MonkeyPatch, final_url: str) -> None:
    monkeypatch.setattr("urllib.request.build_opener", lambda *_h: _RedirectOpener(final_url))
    assert _resolve_share_url_if_needed("https://fb.watch/abc/", "facebook") == (
        "https://www.facebook.com/reel/555",
        "reel",
    )


def test_unresolved_facebook_share_link_fails_clearly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(downloads_dir=tmp_path / "d", config_dir=tmp_path / "c", data_dir=tmp_path / "data")
    settings.ensure_directories()
    monkeypatch.setattr(
        "urllib.request.build_opener",
        lambda *_h: _RedirectOpener("https://www.facebook.com/share/r/zzz/"),
    )
    with pytest.raises(MediaDownloadError, match="paylaşım bağlantısı çözülemedi"):
        VideoDownloader(settings).download(
            "https://www.facebook.com/share/r/zzz/", "facebook", job_id=30, media_kind="share"
        )


def test_facebook_filename_uses_page_name_not_numeric_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(downloads_dir=tmp_path / "d", config_dir=tmp_path / "c", data_dir=tmp_path / "data")
    settings.ensure_directories()

    class _FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def extract_info(self, _url, download=True):
            path = Path(self.opts["outtmpl"]).parent / "v.mp4"
            path.write_bytes(b"video")
            return {
                "id": "555",
                "uploader": "Test Page",
                "uploader_id": "100000000000001",
                "upload_date": "20261202",
                "requested_downloads": [{"filepath": str(path)}],
            }

    monkeypatch.setattr("yt_dlp.YoutubeDL", _FakeYDL)
    monkeypatch.setattr(
        "app.downloader._prepare_ios_mp4",
        lambda src, dst, transcode_if_needed: dst.write_bytes(src.read_bytes()),
    )
    result = VideoDownloader(settings).download(
        "https://www.facebook.com/reel/555", "facebook", job_id=31, media_kind="reel"
    )
    assert result.relative_paths == ["facebook/2026-12-02_Test_Page_555.mp4"]


def test_facebook_post_without_video_explains_photo_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(downloads_dir=tmp_path / "d", config_dir=tmp_path / "c", data_dir=tmp_path / "data")
    settings.ensure_directories()

    def _no_video(*_args):
        raise MediaDownloadError("No video found. Use --cookies for the authentication.")

    dl = VideoDownloader(settings)
    monkeypatch.setattr(dl, "_download_with_yt_dlp", _no_video)
    with pytest.raises(MediaDownloadError, match="fotoğrafı açıp"):
        dl.download("https://www.facebook.com/page/posts/1", "facebook", job_id=32, media_kind="reel")


@pytest.mark.parametrize(("max_height", "expected"), [(0, 1080), (2160, 1080), (720, 720)])
def test_youtube_is_capped_and_takes_one_video(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, max_height: int, expected: int
) -> None:
    settings = Settings(
        downloads_dir=tmp_path / "downloads",
        config_dir=tmp_path / "config",
        data_dir=tmp_path / "data",
        max_video_height=max_height,
    )
    settings.ensure_directories()
    assert (settings.downloads_dir / "youtube").is_dir()
    (settings.cookies_dir / "youtube.txt").write_text("# cookie", encoding="utf-8")
    captured: dict = {}

    class FakeYoutubeDL:
        def __init__(self, opts: dict) -> None:
            captured.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def extract_info(self, _url: str, download: bool = True) -> dict:
            video = settings.tmp_dir / "job_9" / "ytdlp" / "001_dQw4w9WgXcQ.mp4"
            video.write_bytes(b"video")
            return {
                "id": "dQw4w9WgXcQ",
                "uploader_id": "@channel",
                "upload_date": "20261202",
                "requested_downloads": [{"filepath": str(video)}],
            }

    monkeypatch.setattr("app.downloader.yt_dlp.YoutubeDL", FakeYoutubeDL)
    monkeypatch.setattr(
        "app.downloader._prepare_ios_mp4",
        lambda src, dst, transcode_if_needed: dst.write_bytes(src.read_bytes()),
    )

    result = VideoDownloader(settings).download(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", job_id=9, media_kind="reel"
    )

    assert captured["noplaylist"] is True
    # "res" is the shorter side, so a portrait 1080x1920 Short is not cut down to 608x1080.
    assert captured["format"] == "bv*+ba/b"
    assert captured["format_sort"] == [f"res:{expected}", "vcodec:h264", "acodec:aac"]
    assert captured["match_filter"]({"is_live": True}, incomplete=False) is not None
    assert captured["match_filter"]({"is_live": False}, incomplete=False) is None
    assert captured["cookiefile"].endswith("youtube.txt")
    assert result.relative_paths == ["youtube/2026-12-02_channel_dQw4w9WgXcQ.mp4"]


def test_install_flushes_to_disk_while_copying(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unwritten pages count against the container's memory limit; a big copy got it killed."""
    sizes: list[int] = []
    monkeypatch.setattr(downloader, "_COPY_CHUNK", 4)
    monkeypatch.setattr(downloader, "_sync_to_disk", lambda fd: sizes.append(os.fstat(fd).st_size))
    source = tmp_path / "prepared.mp4"
    source.write_bytes(b"0123456789")

    downloader._atomic_install(source, tmp_path / "out" / "video.mp4")

    assert (tmp_path / "out" / "video.mp4").read_bytes() == b"0123456789"
    assert sizes == [10, 4, 8, 10]  # the source first, then the copy after each chunk
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["video.mp4"]


def _hook(progress: int = 0, total: int = 100, **info: str) -> dict:
    return {"status": "downloading", "downloaded_bytes": progress, "total_bytes": total, "info_dict": info}


def test_progress_runs_once_across_video_and_audio() -> None:
    seen: list[int | None] = []
    steps = [
        _hook(0, vcodec="avc1", acodec="none"),
        _hook(50, vcodec="avc1", acodec="none"),
        _hook(100, vcodec="avc1", acodec="none"),
        _hook(0, vcodec="none", acodec="mp4a"),
        _hook(50, vcodec="none", acodec="mp4a"),
    ]
    percent = None
    for step in steps:
        percent = downloader._progress_after(step, percent)
        seen.append(percent)

    assert seen == [0, 45, 90, 90, 95]


def test_progress_of_a_single_file_and_unknown_sizes() -> None:
    assert downloader._progress_after(_hook(30, vcodec="avc1", acodec="aac"), None) == 30
    assert downloader._progress_after(_hook(30, total=0), None) is None
    # a shrinking size estimate never moves the bar back
    assert downloader._progress_after(_hook(10), 40) == 40
    # once the last file is in, merging has no percentage
    assert downloader._progress_after({"status": "finished", "info_dict": {}}, 99) is None
    video_only = {"status": "finished", "info_dict": {"acodec": "none"}}
    assert downloader._progress_after(video_only, 90) == 90


def test_tiktok_photo_author_is_the_handle() -> None:
    # gallery-dl'nin TikTok bilgisi: kullanıcı adı "uniqueId", görünen ad "nickname".
    meta = {"author": {"id": "7400000000000000016", "uniqueId": "ana.b", "nickname": "Ana B"}, "user": "ana.b"}
    assert downloader._extract_author(meta) == "ana.b"


def test_tiktok_video_filename_uses_handle_not_numeric_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(downloads_dir=tmp_path / "d", config_dir=tmp_path / "c", data_dir=tmp_path / "data")
    settings.ensure_directories()

    class _FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def extract_info(self, _url, download=True):
            path = Path(self.opts["outtmpl"]).parent / "v.mp4"
            path.write_bytes(b"video")
            return {
                "id": "777",
                "uploader": "ana.b",
                "uploader_id": "7400000000000000016",
                "channel": "Ana B",
                "channel_id": "MS4wLjABAAAA",
                "upload_date": "20261202",
                "requested_downloads": [{"filepath": str(path)}],
            }

    monkeypatch.setattr("yt_dlp.YoutubeDL", _FakeYDL)
    monkeypatch.setattr(
        "app.downloader._prepare_ios_mp4",
        lambda src, dst, transcode_if_needed: dst.write_bytes(src.read_bytes()),
    )
    result = VideoDownloader(settings).download(
        "https://www.tiktok.com/@/video/777", "tiktok", job_id=32, media_kind="reel"
    )
    assert result.relative_paths == ["tiktok/2026-12-02_ana.b_777.mp4"]
