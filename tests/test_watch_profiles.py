"""Profile link parsing for profile watch."""

import json
from pathlib import Path

import pytest

from app.watch.profiles import (
    ProfileRef,
    ProfileURLError,
    display_name,
    feed_requires_cookie,
    feed_source_url,
    feeds_for,
    parse_profile_url,
    profile_url,
)


EXAMPLES = json.loads((Path(__file__).parent / "profile-links.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("raw,platform,username", EXAMPLES["valid"])
def test_parse_profile_url_variants(raw: str, platform: str, username: str) -> None:
    assert parse_profile_url(raw) == ProfileRef(platform, username)


@pytest.mark.parametrize("raw", EXAMPLES["invalid"])
def test_parse_profile_url_rejects(raw: str) -> None:
    with pytest.raises(ProfileURLError):
        parse_profile_url(raw)


def test_feed_tables() -> None:
    assert feeds_for("instagram") == ("posts", "stories")
    assert feeds_for("x") == ("posts", "avatar")
    assert feeds_for("tiktok") == ("posts", "stories", "avatar")
    assert feed_requires_cookie("instagram", "stories")
    assert not feed_requires_cookie("x", "posts")
    assert not feed_requires_cookie("instagram", "posts")
    assert not feed_requires_cookie("tiktok", "stories")
    assert feed_source_url("instagram", "ayse", "stories") == "https://www.instagram.com/stories/ayse/"
    assert feed_source_url("instagram", "ayse", "posts") == "https://www.instagram.com/ayse/posts/"
    assert feed_source_url("x", "mehmet", "posts") == "https://x.com/mehmet/posts"
    assert feed_source_url("tiktok", "zeynep", "stories") == "https://www.tiktok.com/@zeynep/stories"
    assert profile_url("tiktok", "zeynep") == "https://www.tiktok.com/@zeynep"
    assert profile_url("instagram", "ayse") == "https://www.instagram.com/ayse/"


def test_youtube_names_and_links() -> None:
    assert feeds_for("youtube") == ("posts", "avatar") and not feed_requires_cookie("youtube", "posts")
    assert profile_url("youtube", "ornek") == "https://www.youtube.com/@ornek"
    assert profile_url("youtube", "ünlü") == "https://www.youtube.com/@%C3%BCnl%C3%BC"
    assert profile_url("youtube", "channel/UCLA_DiR1FfKNvjuUpBHmylQ").endswith("/channel/UCLA_DiR1FfKNvjuUpBHmylQ")
    assert profile_url("youtube", "c/ornek") == "https://www.youtube.com/c/ornek"
    assert [display_name("youtube", n) for n in ("ornek", "c/ornek", "user/ornek")] == ["@ornek", "ornek", "ornek"]
    assert display_name("x", "mehmet") == "@mehmet"
