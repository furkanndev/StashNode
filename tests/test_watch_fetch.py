"""Turning gallery-dl metadata into watch entries."""

from datetime import datetime, timezone

from app.downloader import _friendly_download_error, looks_like_auth_error
from app.watch.fetch import entries_from_kwdicts

DATE = datetime(2026, 12, 22, 9)  # gallery-dl gives naive UTC


def test_downloader_auth_wording_unchanged() -> None:
    text = _friendly_download_error("instagram", "Login required")
    assert text.startswith("Platform erişimi engelledi veya oturum istiyor.")
    assert "`config/cookies/instagram.txt`" in text
    assert _friendly_download_error("x", "requested user could not be found").startswith("İstenen kullanıcı bulunamadı.")


def test_looks_like_auth_error() -> None:
    assert looks_like_auth_error("HTTP 429 Too Many Requests")
    assert looks_like_auth_error("Unauthorized logged out query.")
    assert not looks_like_auth_error("Requested user could not be found")


def test_instagram_carousel_collapses_to_one_entry() -> None:
    kw = [
        {"post_id": "1", "post_shortcode": "C8a", "media_id": "11", "description": "Merhaba",
         "display_url": "https://cdn/1.jpg", "date": DATE},
        {"post_id": "1", "post_shortcode": "C8a", "media_id": "12", "description": "Merhaba",
         "display_url": "https://cdn/2.jpg", "date": DATE},
    ]
    [e] = entries_from_kwdicts("instagram", "ayse", "posts", kw)
    assert e.key == "posts:1" and e.kind == "posts"
    assert e.url == "https://www.instagram.com/p/C8a/"
    assert e.caption == "Merhaba" and e.thumbnail == "https://cdn/1.jpg"
    assert e.date == datetime(2026, 12, 22, 9, tzinfo=timezone.utc)


def test_instagram_stories_use_media_id() -> None:
    # In a story reel post_id is the reel (user) id, the same for every story.
    kw = [
        {"post_id": "99", "media_id": "501", "display_url": "https://cdn/s1.jpg", "date": DATE},
        {"post_id": "99", "media_id": "502", "display_url": "https://cdn/s2.jpg", "date": DATE},
    ]
    entries = entries_from_kwdicts("instagram", "ayse", "stories", kw)
    assert [e.key for e in entries] == ["stories:501", "stories:502"]
    assert entries[0].url == "https://www.instagram.com/stories/ayse/501/"
    assert entries[0].caption is None


def test_x_tweet_url_and_text() -> None:
    kw = [
        {"tweet_id": 7, "content": "Selam 🌸", "date": DATE, "extension": "jpg", "_url": "https://pbs/7.jpg"},
        {"tweet_id": 7, "content": "Selam 🌸", "date": DATE, "extension": "mp4", "_url": "https://video/7.mp4"},
        {"tweet_id": 8, "content": "yalnız metin", "date": DATE, "extension": "txt", "_url": "text:yalnız metin"},
    ]
    a, b = entries_from_kwdicts("x", "mehmet", "posts", kw)
    assert (a.key, a.url, a.caption, a.thumbnail) == ("posts:7", "https://x.com/mehmet/status/7", "Selam 🌸", "https://pbs/7.jpg")
    assert (b.key, b.thumbnail) == ("posts:8", None)


def test_tiktok_entry() -> None:
    kw = [{"id": "7300", "desc": "dans", "date": DATE}]
    [e] = entries_from_kwdicts("tiktok", "zeynep", "posts", kw)
    assert (e.key, e.url, e.caption) == ("posts:7300", "https://www.tiktok.com/@zeynep/video/7300", "dans")
    [s] = entries_from_kwdicts("tiktok", "zeynep", "stories", [{"id": "7301", "desc": "", "date": None}])
    assert s.key == "stories:7301" and s.caption is None and s.date is None


def test_entries_without_id_are_skipped() -> None:
    assert entries_from_kwdicts("tiktok", "zeynep", "posts", [{"desc": "x"}]) == []


def test_tiktok_entries_from_listing_urls() -> None:
    from app.watch.fetch import tiktok_entries_from_urls

    urls = [
        "https://www.tiktok.com/@zeynep/video/7700000000000000021",
        "https://www.tiktok.com/@zeynep/photo/7700000000000000020",
        "https://www.tiktok.com/@zeynep/video/7700000000000000021",
        "https://www.tiktok.com/@zeynep",
    ]
    entries = tiktok_entries_from_urls("zeynep", "posts", urls)
    assert [e.key for e in entries] == ["posts:7700000000000000021", "posts:7700000000000000020"]
    assert entries[0].url == "https://www.tiktok.com/@zeynep/video/7700000000000000021"
    assert entries[1].url == "https://www.tiktok.com/@zeynep/photo/7700000000000000020"
    # A TikTok id carries its creation time in the top 32 bits.
    assert entries[0].date == datetime.fromtimestamp(7700000000000000021 >> 32, tz=timezone.utc)
    assert entries[0].caption is None and entries[0].thumbnail is None


def test_failure_classification() -> None:
    from app.watch.fetch import classify_failure

    # A TikTok account with no story up is an empty feed, not a failure.
    assert classify_failure("tiktok", "stories", "https://www.tiktok.com/@a: could not extract any stories for this user", used_cookie=False) is None
    # Logged out, Instagram answers "user not found" for profiles that exist: that means "log in".
    err = classify_failure("instagram", "posts", "NotFoundError: Requested user could not be found", used_cookie=False)
    assert err is not None and err.auth is True
    # With a session the same answer means the account is really gone.
    err = classify_failure("instagram", "posts", "NotFoundError: Requested user could not be found", used_cookie=True)
    assert err is not None and err.auth is False
    err = classify_failure("x", "posts", "HTTP 429 rate-limit", used_cookie=True)
    assert err is not None and err.auth is True
    assert len(classify_failure("tiktok", "posts", "x" * 500, used_cookie=False).args[0]) == 300


def test_list_job_collects_text_only_tweets() -> None:
    from app.watch.fetch import _ListJob

    job = _ListJob.__new__(_ListJob)
    job._collected = []
    job.handle_directory({"tweet_id": 8, "content": "yalnız metin", "date": DATE})
    job.handle_directory({"tweet_id": 7, "content": "foto", "date": DATE})
    job.handle_url("https://pbs/7.jpg", {"tweet_id": 7, "content": "foto", "date": DATE, "extension": "jpg"})
    entries = entries_from_kwdicts("x", "mehmet", "posts", job._collected)
    assert [(e.key, e.caption, e.thumbnail) for e in entries] == [
        ("posts:8", "yalnız metin", None),
        ("posts:7", "foto", "https://pbs/7.jpg"),
    ]


def test_null_datetime_means_no_date() -> None:
    import gallery_dl.dt

    [e] = entries_from_kwdicts("x", "m", "posts", [{"tweet_id": 1, "date": gallery_dl.dt.NONE}])
    assert e.date is None


def test_failed_listing_followed_by_empty_marker_is_an_error() -> None:
    from app.watch.fetch import classify_messages

    messages = [
        "https://www.tiktok.com/@a: failed to retrieve posts page 1",
        "Could not extract any posts from TikTok user a, try extracting post information using yt-dlp",
    ]
    err = classify_messages("tiktok", "posts", messages, used_cookie=False)
    assert err is not None and "failed to retrieve" in str(err)
    assert classify_messages("tiktok", "stories", ["https://www.tiktok.com/@a: could not extract any stories for this user"], used_cookie=False) is None


def test_fetch_feed_limits_retries_and_waits(monkeypatch, tmp_path) -> None:
    import gallery_dl.config
    import gallery_dl.extractor

    import pytest
    from app.watch.fetch import FeedFetchError, fetch_feed

    seen = {}
    real_set = gallery_dl.config.set
    monkeypatch.setattr(gallery_dl.config, "set", lambda path, key, value: (seen.__setitem__((path, key), value), real_set(path, key, value)))
    monkeypatch.setattr(gallery_dl.extractor, "find", lambda url: None)
    with pytest.raises(FeedFetchError):
        fetch_feed("x", "mehmet", "posts", None, cache_path=tmp_path / "c.sqlite3")
    assert seen[(("extractor",), "retries")] == 1
    assert seen[(("extractor",), "timeout")] == 20
    assert seen[(("extractor", "twitter"), "ratelimit")] == "abort"
    assert gallery_dl.config._config == {}  # cleared for the downloader


def test_x_asks_for_the_posts_list_that_visitors_may_read() -> None:
    """gallery-dl 1.32.22 moved it: /tweets became "posts and replies", which needs a login."""
    import gallery_dl.extractor

    from app.watch.profiles import feed_source_url

    class Api:
        def __getattr__(self, name):
            return lambda user: (name, user)

    extr = gallery_dl.extractor.find(feed_source_url("x", "ornek", "posts"))
    extr.api, extr.user = Api(), "ornek"
    assert extr.tweets() == ("user_original_timeline", "ornek")
