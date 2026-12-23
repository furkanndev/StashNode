"""Tests for URL validation, normalization, and Samba-safe filename helpers."""

from datetime import datetime

import gallery_dl.dt
import pytest

from app.url_utils import (
    UnsupportedURLError,
    build_output_filename,
    format_media_date,
    normalize_target_folder,
    parse_and_normalize_url,
    sanitize_filename_part,
)


@pytest.mark.parametrize(
    ("raw_input", "expected_platform", "expected_canonical", "expected_kind", "expected_dynamic"),
    [
        (
            "https://www.instagram.com/reel/C8abcDEF123/?igsh=MW9xYzQ=",
            "instagram",
            "https://www.instagram.com/reel/C8abcDEF123/",
            "reel",
            False,
        ),
        (
            "https://instagram.com/reels/C8abcDEF123",
            "instagram",
            "https://www.instagram.com/reel/C8abcDEF123/",
            "reel",
            False,
        ),
        (
            "https://m.instagram.com/some_creator/reel/C8abcDEF123/?utm_source=ig_web",
            "instagram",
            "https://www.instagram.com/reel/C8abcDEF123/",
            "reel",
            False,
        ),
        (
            "https://instagr.am/p/C8postXYZ/?img_index=1",
            "instagram",
            "https://www.instagram.com/p/C8postXYZ/",
            "post",
            False,
        ),
        (
            "https://www.instagram.com/some_user/p/C8postXYZ/?igsh=abc",
            "instagram",
            "https://www.instagram.com/p/C8postXYZ/",
            "post",
            False,
        ),
        (
            "https://www.instagram.com/stories/ORNEK_Official/34567890123_999/?igsh=xyz",
            "instagram",
            "https://www.instagram.com/stories/ornek_official/34567890123/",
            "story",
            False,
        ),
        (
            "https://www.instagram.com/stories/ORNEK_Official/",
            "instagram",
            "https://www.instagram.com/stories/ornek_official/",
            "story",
            True,
        ),
        (
            "https://www.instagram.com/stories/highlights/17890123456/?igsh=abc",
            "instagram",
            "https://www.instagram.com/stories/highlights/17890123456/",
            "story",
            True,
        ),
        (
            "https://www.instagram.com/s/aGlnaGxpZ2h0OjE3ODkwMTIz/?story_media_id=987654321_111&igsh=abc",
            "instagram",
            "https://www.instagram.com/s/aGlnaGxpZ2h0OjE3ODkwMTIz?story_media_id=987654321",
            "story",
            False,
        ),
        (
            "https://www.instagram.com/s/aGlnaGxpZ2h0OjE3ODkwMTIz/",
            "instagram",
            "https://www.instagram.com/s/aGlnaGxpZ2h0OjE3ODkwMTIz",
            "story",
            True,
        ),
        (
            "https://www.instagram.com/share/reel/BA123456/",
            "instagram",
            "https://www.instagram.com/share/reel/BA123456/",
            "share",
            False,
        ),
        (
            "https://www.instagram.com/share/BA987654/",
            "instagram",
            "https://www.instagram.com/share/BA987654/",
            "share",
            False,
        ),
        (
            "https://twitter.com/statuses/987654321",
            "x",
            "https://x.com/i/status/987654321",
            "post",
            False,
        ),
        (
            "https://x.com/ORNEK/status/186352419023456?s=46&t=abc123",
            "x",
            "https://x.com/ORNEK/status/186352419023456",
            "post",
            False,
        ),
        (
            "https://mobile.twitter.com/ORNEK/status/186352419023456/video/1?s=20",
            "x",
            "https://x.com/ORNEK/status/186352419023456",
            "post",
            False,
        ),
        (
            "https://fixvx.com/ORNEK/status/186352419023456/photo/2",
            "x",
            "https://x.com/ORNEK/status/186352419023456",
            "post",
            False,
        ),
        (
            "https://vxtwitter.com/i/web/status/186352419023456",
            "x",
            "https://x.com/i/status/186352419023456",
            "post",
            False,
        ),
        (
            "Harika gönderi: https://x.com/user1/status/999888777?t=xyz)",
            "x",
            "https://x.com/user1/status/999888777",
            "post",
            False,
        ),
        (
            "https://www.tiktok.com/@creator/video/7345678901234567890?is_from_webapp=1",
            "tiktok",
            "https://www.tiktok.com/@creator/video/7345678901234567890",
            "reel",
            False,
        ),
        (
            "https://www.tiktok.com/@creator/photo/7345678901234567891",
            "tiktok",
            "https://www.tiktok.com/@creator/photo/7345678901234567891",
            "post",
            False,
        ),
        (
            "https://vm.tiktok.com/ZM8abcDEF/",
            "tiktok",
            "https://vm.tiktok.com/ZM8abcDEF/",
            "share",
            False,
        ),
        (
            "https://vt.tiktok.com/ZS8xyz123/",
            "tiktok",
            "https://vt.tiktok.com/ZS8xyz123/",
            "share",
            False,
        ),
        (
            "https://www.tiktok.com/t/ZT8qwert/",
            "tiktok",
            "https://www.tiktok.com/t/ZT8qwert/",
            "share",
            False,
        ),
    ],
)
def test_parse_and_normalize_valid_urls(
    raw_input: str,
    expected_platform: str,
    expected_canonical: str,
    expected_kind: str,
    expected_dynamic: bool,
) -> None:
    parsed = parse_and_normalize_url(raw_input)
    assert parsed.platform == expected_platform
    assert parsed.canonical_url == expected_canonical
    assert parsed.media_kind == expected_kind
    assert parsed.is_dynamic is expected_dynamic


@pytest.mark.parametrize(
    "bad_input",
    [
        "",
        "   ",
        "merhaba dünya",
        "https://www.youtube.com/playlist?list=PL12345",
        "https://www.youtube.com/@channel",
        "https://www.youtube.com/watch?v=tooShort",
        "https://www.youtube.com/live/dQw4w9WgXcQ",
        "https://www.tiktok.com/@user",
        "https://www.instagram.com/ornek/",
        "https://www.instagram.com/reels/audio/123456789/",
        "https://www.instagram.com/stories/me/",
        "https://www.instagram.com/stories/highlights/",
        "https://www.instagram.com/stories/highlights/notanumber/",
        "https://www.instagram.com/s/notAHighlightToken/",
        "https://www.instagram.com/share/s/123/",
        "https://x.com/ornek",
        "https://x.com/ornek/status/notanumber",
        "https://x.com/ornek/status/12345/quotes",
        "http://127.0.0.1:8484/health",
        "file:///etc/passwd",
    ],
)
def test_parse_and_normalize_rejects_invalid_urls(bad_input: str) -> None:
    with pytest.raises(UnsupportedURLError):
        parse_and_normalize_url(bad_input)


@pytest.mark.parametrize(
    "raw_input",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1&t=42s",
        "https://youtu.be/dQw4w9WgXcQ?si=abc",
        "https://m.youtube.com/shorts/dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
)
def test_youtube_links_become_one_watch_url(raw_input: str) -> None:
    parsed = parse_and_normalize_url(raw_input)
    assert (parsed.platform, parsed.canonical_url, parsed.media_kind) == (
        "youtube",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "reel",
    )


def test_sanitize_filename_part_handles_special_chars_and_reserved_names() -> None:
    assert sanitize_filename_part("Çağrı_Yılmaz 🚀:*/?") == "Cagr_Ylmaz"
    assert sanitize_filename_part("CON") == "unknown"
    assert sanitize_filename_part("...___...") == "unknown"
    assert sanitize_filename_part("very_long_username_" + "a" * 50, max_len=16) == "very_long_userna"


def test_format_media_date_ignores_falsy_gallery_dl_none() -> None:
    # gallery-dl dt.NONE is an instance of datetime(1, 1, 1) that evaluates to False.
    formatted = format_media_date(date_obj=gallery_dl.dt.NONE)
    assert not formatted.startswith("0001")
    assert format_media_date(date_obj=datetime(2026, 11, 25, 14, 0)) == "2026-11-25"


def test_build_output_filename_single_multi_and_images() -> None:
    single = build_output_filename(
        upload_date="20261202",
        timestamp=None,
        author="ornek_official",
        media_id="C8abc123",
        index=1,
        total=1,
    )
    assert single == "2026-12-02_ornek_official_C8abc123.mp4"

    multi_photo = build_output_filename(
        upload_date=None,
        timestamp=1733155200,
        author="spacex",
        media_id=1863524190,
        index=2,
        total=3,
        extension="jpg",
    )
    assert multi_photo == "2024-12-02_spacex_1863524190_2.jpg"


def test_normalize_target_folder() -> None:
    assert normalize_target_folder(None) is None
    assert normalize_target_folder("   ") is None
    assert normalize_target_folder("medias/tiktok/edits") == "medias/tiktok/edits"
    assert normalize_target_folder(r" \medias\tiktok\edits\ ") == "medias/tiktok/edits"

    for bad in ("../etc", "medias/../secret", "./edits", "C:/temp", "CON"):
        with pytest.raises(UnsupportedURLError):
            normalize_target_folder(bad)


@pytest.mark.parametrize(
    ("raw", "canonical", "kind"),
    [
        ("https://www.facebook.com/reel/1100000000000006?mibextid=abc", "https://www.facebook.com/reel/1100000000000006", "reel"),
        ("https://m.facebook.com/watch/?v=640000000000014&ref=sharing", "https://www.facebook.com/watch/?v=640000000000014", "reel"),
        ("https://web.facebook.com/video.php?v=270000000000011", "https://www.facebook.com/watch/?v=270000000000011", "reel"),
        ("https://www.facebook.com/ornek/videos/10000000000000004/", "https://www.facebook.com/watch/?v=10000000000000004", "reel"),
        ("https://www.facebook.com/page/videos/vb.22819/10000000000000003/", "https://www.facebook.com/watch/?v=10000000000000003", "reel"),
        ("https://www.facebook.com/page/posts/pfbid0abc?__cft__=x", "https://www.facebook.com/page/posts/pfbid0abc", "reel"),
        ("https://www.facebook.com/groups/123/permalink/456/", "https://www.facebook.com/groups/123/permalink/456", "reel"),
        ("https://m.facebook.com/story.php?story_fbid=103&id=116&sfnsn=mo", "https://www.facebook.com/permalink.php?story_fbid=103&id=116", "reel"),
        ("https://www.facebook.com/photo/?fbid=101&set=a.5", "https://www.facebook.com/photo/?fbid=101", "post"),
        ("https://www.facebook.com/page/photos/a.5/101/", "https://www.facebook.com/photo/?fbid=101", "post"),
        ("https://www.facebook.com/share/r/1AbCd/?mibextid=x", "https://www.facebook.com/share/r/1AbCd/", "share"),
        ("https://www.facebook.com/share/1AbCd/", "https://www.facebook.com/share/1AbCd/", "share"),
        ("https://fb.watch/abcDEF/", "https://fb.watch/abcDEF/", "share"),
        ("https://tr-tr.facebook.com/reel/123", "https://www.facebook.com/reel/123", "reel"),
        ("https://www.facebook.com/groups/151/posts/d41d8cd9/201/?app=fbl", "https://www.facebook.com/groups/151/posts/201", "reel"),
    ],
)
def test_facebook_urls(raw: str, canonical: str, kind: str) -> None:
    parsed = parse_and_normalize_url(raw)
    assert (parsed.platform, parsed.canonical_url, parsed.media_kind) == ("facebook", canonical, kind)


@pytest.mark.parametrize(
    "raw",
    [
        "https://www.facebook.com/",
        "https://www.facebook.com/somepage",
        "https://www.facebook.com/watch/",
        "https://www.facebook.com/stories/123/abc",
        "https://www.facebook.com/media/set/?set=a.123",
        "https://fb.watch/",
    ],
)
def test_facebook_rejects_unsupported(raw: str) -> None:
    with pytest.raises(UnsupportedURLError):
        parse_and_normalize_url(raw)
