"""Watching for a changed profile photo."""

import random
import sqlite3
import urllib.error
from datetime import timedelta
from pathlib import Path

import pytest

from app.watch.avatar import AVATAR_INTERVAL, avatar_entry, same_avatar
from app.watch.detect import FeedFetchError
from app.watch.fetch import make_fetcher
from app.watch.notify import item_notification
from app.watch.profiles import feed_source_url, feeds_for
from app.watch.store import WatchStore
from test_watch_service import env, later, run  # noqa: F401  (env is a fixture)

X_URL = "https://pbs.twimg.com/profile_images/13211/0ZxKlEKB.jpg"
HALF_DAY = 14  # hours; checks are up to a tenth late


def photo(name: str, data: bytes | None = None):
    url = f"https://pbs.twimg.com/profile_images/1/{name}.jpg"
    return avatar_entry("x", "ornek", url, opener=lambda _url: data or name.encode())


def test_no_photo_feed_on_instagram() -> None:
    assert [p for p in ("instagram", "x", "tiktok", "youtube") if "avatar" in feeds_for(p)] == ["x", "tiktok", "youtube"]
    assert feed_source_url("x", "ornek", "avatar") == "https://x.com/ornek/photo"
    assert feed_source_url("tiktok", "ornek", "avatar") == "https://www.tiktok.com/@ornek/avatar"


def test_a_photo_is_known_by_its_address_or_its_bytes() -> None:
    def key(url: str, data: bytes) -> str:
        return avatar_entry("tiktok", "ornek", url, opener=lambda _url: data).key

    base = "https://p16-common-sign.tiktokcdn.com/tos-maliva-avt-0068/"
    first = key(base + "e514~tplv:1080:1080.jpeg?x-expires=1&x-signature=a", b"one")
    assert same_avatar(first, key("https://p77.tiktokcdn.com/tos-useast/e514~tplv:720:720.jpeg?x-expires=2", b"smaller"))
    assert same_avatar(first, key(base + "ffff~tplv:1080:1080.jpeg", b"one"))
    assert not same_avatar(first, key(base + "ffff~tplv:1080:1080.jpeg", b"two"))
    yt = "https://yt3.googleusercontent.com/eIf5-_Ag=s"
    assert same_avatar(key(yt + "900-c-k", b"a"), key(yt + "176-c", b"b"))


def test_an_unreadable_photo_is_an_error() -> None:
    def refuse(url: str) -> bytes:
        raise urllib.error.HTTPError(url, 403, "x", {}, None)

    for opener in (refuse, lambda _url: b""):
        with pytest.raises(FeedFetchError):
            avatar_entry("x", "ornek", X_URL, opener=opener)
    with pytest.raises(FeedFetchError):
        avatar_entry("x", "ornek", "file:///etc/passwd", opener=lambda _url: b"x")


def test_youtube_photo_comes_from_the_channel_page(monkeypatch, tmp_path: Path) -> None:
    asked: list[str] = []
    picture = "https://yt3.googleusercontent.com/abc=s900-c-k"

    def web(url: str) -> bytes:
        asked.append(url)
        return b"jpg" if url == picture else f'<meta property="og:image" content="{picture}">'.encode()

    monkeypatch.setattr("app.watch.avatar.open_url", web)
    fetch = make_fetcher(tmp_path / "c.sqlite3")
    [entry] = fetch("youtube", "ornek", "avatar", None)
    assert asked == ["https://www.youtube.com/@ornek", picture]
    assert (entry.kind, entry.thumbnail, entry.url) == ("avatar", picture, "https://www.youtube.com/@ornek")
    monkeypatch.setattr("app.watch.avatar.open_url", lambda _url: b"<html></html>")
    with pytest.raises(FeedFetchError):
        fetch("youtube", "ornek", "avatar", None)


def test_gallery_dl_photo_and_the_default_one(monkeypatch, tmp_path: Path) -> None:
    found = [X_URL]
    monkeypatch.setattr("app.watch.fetch.list_avatar", lambda *_args, **_kwargs: found)
    monkeypatch.setattr("app.watch.avatar.open_url", lambda _url: b"jpg")
    fetch = make_fetcher(tmp_path / "c.sqlite3")
    [entry] = fetch("x", "ornek", "avatar", None)
    assert entry.thumbnail == X_URL
    found.clear()  # an account without a photo of its own
    assert fetch("x", "ornek", "avatar", None) == []


def test_nothing_found_is_an_error_except_on_x(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr("app.watch.fetch._ListJob.run", lambda _self: 0)
    fetch = make_fetcher(tmp_path / "c.sqlite3")
    assert fetch("x", "ornek", "avatar", None) == []
    with pytest.raises(FeedFetchError):
        fetch("tiktok", "ornek", "avatar", None)


def test_only_a_change_is_told_and_going_back_is_one_too(env) -> None:  # noqa: F811
    env.svc.add_profile("https://x.com/ornek")
    # first look, same, moved address, failed read, new, same, back to the first
    steps = [
        [photo("a")], [photo("a")], [photo("moved", b"a")], FeedFetchError("HTTP 500", auth=False),
        [photo("b")], [photo("b")], [photo("a")],
    ]
    told = []
    for answer in steps:
        env.fetcher.set("x", "ornek", "avatar", answer)
        run(env.svc.run_due_once())
        told.append(len(env.channel.sent))
        later(env, HALF_DAY)
    assert told == [0, 0, 0, 0, 1, 1, 2]
    first = env.channel.sent[0]
    assert (first.title, first.body, first.click_url) == ("@ornek · X", "Profil fotoğrafı değişti", "https://x.com/ornek")
    assert first.image_url.endswith("/b.jpg")


def test_a_first_photo_after_none_is_told(env) -> None:  # noqa: F811
    env.svc.add_profile("https://x.com/ornek")
    run(env.svc.run_due_once())  # no photo of its own
    env.fetcher.set("x", "ornek", "avatar", [photo("a")])
    later(env, HALF_DAY)
    run(env.svc.run_due_once())
    assert env.channel.bodies == ["Profil fotoğrafı değişti"]


def test_photos_are_looked_at_twice_a_day(env) -> None:  # noqa: F811
    env.svc.add_profile("https://x.com/ornek")
    for _ in range(24):
        run(env.svc.run_due_once())
        later(env, 1)
    kinds = [call[2] for call in env.fetcher.calls]
    assert kinds.count("avatar") <= 3 and kinds.count("posts") > 15
    # A shorter interval for posts leaves the photo alone.
    before = {f.kind: f.next_check_at for f in env.store.feeds_of(1)}
    env.store.cap_next_checks("x", env.clock.now.isoformat(timespec="seconds"))
    after = {f.kind: f.next_check_at for f in env.store.feeds_of(1)}
    assert after["avatar"] == before["avatar"] and AVATAR_INTERVAL == timedelta(hours=12)


def test_photo_failures_send_no_alert(env) -> None:  # noqa: F811
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.fetcher.set("tiktok", "zeynep", "avatar", FeedFetchError("HTTP 403", auth=True))
    for _ in range(5):
        run(env.svc.run_due_once())
        later(env, HALF_DAY)
    env.fetcher.set("tiktok", "zeynep", "avatar", [])
    run(env.svc.run_due_once())
    assert env.channel.sent == []


def test_accounts_from_before_get_the_photo_feed_once(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    WatchStore(path).close()
    with sqlite3.connect(path) as db:
        for n, platform in enumerate(("x", "instagram"), 1):
            db.execute("INSERT INTO watched_profiles VALUES (?, ?, 'ornek', '2026-12-01T00:00:00+00:00', 0)", (n, platform))
            db.execute("INSERT INTO watch_feeds (profile_id, kind, baseline_done, next_check_at) VALUES (?, 'posts', 1, 'z')", (n,))
        db.execute("INSERT INTO watch_feeds (profile_id, kind, next_check_at) VALUES (2, 'stories', 'z')")
    db.close()
    for _ in range(2):
        store = WatchStore(path)
        assert [(f.kind, f.baseline_done) for f in store.feeds_of(1)] == [("posts", True), ("avatar", False)]
        assert [f.kind for f in store.feeds_of(2)] == ["posts", "stories"]
        store.close()
