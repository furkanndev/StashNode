"""Profile link parsing for profile watch."""

import pytest

from app.watch.profiles import (
    ProfileRef,
    ProfileURLError,
    feed_requires_cookie,
    feed_source_url,
    feeds_for,
    parse_profile_url,
    profile_url,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://www.instagram.com/Ayse.K_1/", ("instagram", "ayse.k_1")),
        ("instagram.com/ayse/reels/", ("instagram", "ayse")),
        ("https://x.com/Mehmet/media", ("x", "mehmet")),
        ("https://twitter.com/mehmet?s=20", ("x", "mehmet")),
        ("https://m.tiktok.com/@zeynep", ("tiktok", "zeynep")),
        ("  https://www.tiktok.com/@zeynep?lang=tr ", ("tiktok", "zeynep")),
    ],
)
def test_parse_profile_url_variants(raw: str, expected: tuple[str, str]) -> None:
    assert parse_profile_url(raw) == ProfileRef(*expected)


@pytest.mark.parametrize(
    "raw",
    [
        "https://www.instagram.com/p/C8abc/",
        "https://www.instagram.com/reel/C8abc/",
        "https://www.instagram.com/stories/ayse/123/",
        "https://x.com/mehmet/status/1",
        "https://www.tiktok.com/@zeynep/video/1",
        "https://x.com/home",
        "https://youtube.com/@a",
        "merhaba",
        "",
    ],
)
def test_parse_profile_url_rejects(raw: str) -> None:
    with pytest.raises(ProfileURLError):
        parse_profile_url(raw)


def test_feed_tables() -> None:
    assert feeds_for("instagram") == ("posts", "stories")
    assert feeds_for("x") == ("posts",)
    assert feeds_for("tiktok") == ("posts", "stories")
    assert feed_requires_cookie("instagram", "stories")
    assert feed_requires_cookie("x", "posts")
    assert not feed_requires_cookie("instagram", "posts")
    assert not feed_requires_cookie("tiktok", "stories")
    assert feed_source_url("instagram", "ayse", "stories") == "https://www.instagram.com/stories/ayse/"
    assert feed_source_url("instagram", "ayse", "posts") == "https://www.instagram.com/ayse/posts/"
    assert feed_source_url("x", "mehmet", "posts") == "https://x.com/mehmet/tweets"
    assert feed_source_url("tiktok", "zeynep", "stories") == "https://www.tiktok.com/@zeynep/stories"
    assert profile_url("tiktok", "zeynep") == "https://www.tiktok.com/@zeynep"
    assert profile_url("instagram", "ayse") == "https://www.instagram.com/ayse/"
