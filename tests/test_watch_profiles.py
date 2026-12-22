"""Profile link parsing for profile watch."""

import json
from pathlib import Path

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
    assert feeds_for("x") == ("posts",)
    assert feeds_for("tiktok") == ("posts", "stories")
    assert feed_requires_cookie("instagram", "stories")
    assert not feed_requires_cookie("x", "posts")
    assert not feed_requires_cookie("instagram", "posts")
    assert not feed_requires_cookie("tiktok", "stories")
    assert feed_source_url("instagram", "ayse", "stories") == "https://www.instagram.com/stories/ayse/"
    assert feed_source_url("instagram", "ayse", "posts") == "https://www.instagram.com/ayse/posts/"
    assert feed_source_url("x", "mehmet", "posts") == "https://x.com/mehmet/tweets"
    assert feed_source_url("tiktok", "zeynep", "stories") == "https://www.tiktok.com/@zeynep/stories"
    assert profile_url("tiktok", "zeynep") == "https://www.tiktok.com/@zeynep"
    assert profile_url("instagram", "ayse") == "https://www.instagram.com/ayse/"
