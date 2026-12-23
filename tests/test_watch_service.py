"""WatchService: checks, delivery, error alerts and scheduling."""

import asyncio
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.config import Settings
from app.watch.detect import FeedEntry
from app.watch.fetch import FeedFetchError
from app.watch.notify import NotifyError
from app.watch.service import WatchService
from app.watch.store import WatchStore

START = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


class FakeChannel:
    def __init__(self, name: str = "ntfy", fail: bool = False) -> None:
        self.name, self.fail, self.sent = name, fail, []

    def send(self, notification) -> None:
        if self.fail:
            raise NotifyError("down")
        self.sent.append(notification)

    @property
    def bodies(self) -> list[str]:
        return [n.body for n in self.sent]


class FakeFetcher:
    """Answers by (platform, user, kind, cookie_used); a callable answer is called first."""

    def __init__(self) -> None:
        self.answers: dict = {}
        self.calls: list[tuple] = []

    def set(self, platform, user, kind, answer, *, cookie: bool = False) -> None:
        self.answers[(platform, user, kind, cookie)] = answer

    def __call__(self, platform, user, kind, cookie_file):
        key = (platform, user, kind, cookie_file is not None)
        self.calls.append(key)
        answer = self.answers.get(key, [])
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return list(answer)


def entry(key: str, kind: str = "posts", hours_after_start: float = 1) -> FeedEntry:
    return FeedEntry(key=key, kind=kind, url=f"https://e/{key}", caption=None, thumbnail=None,
                     date=START + timedelta(hours=hours_after_start))


def run(coro):
    return asyncio.run(coro)


async def no_sleep(_seconds: float) -> None:
    return None


@pytest.fixture
def env(tmp_path: Path):
    settings = Settings(downloads_dir=tmp_path / "d", config_dir=tmp_path / "c", data_dir=tmp_path / "x")
    settings.ensure_directories()
    store = WatchStore(settings.db_path)
    clock, fetcher, channel = Clock(), FakeFetcher(), FakeChannel()

    def make(channels=None) -> WatchService:
        return WatchService(settings, store, fetcher, [channel] if channels is None else channels,
                            clock=clock, rand=random.Random(1), sleep=no_sleep)

    class Env:
        pass

    e = Env()
    e.settings, e.store, e.clock, e.fetcher, e.channel, e.make = settings, store, clock, fetcher, channel, make
    e.svc = make()

    def cookie(platform: str) -> None:
        (settings.watch_cookies_dir / f"{platform}.txt").write_text("# Netscape HTTP Cookie File\nx", encoding="utf-8")

    e.cookie = cookie
    yield e
    store.close()


def later(env, hours: float = 1) -> None:
    env.clock.advance(hours=hours)


def test_baseline_sends_nothing(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:1"), entry("posts:2")])
    run(env.svc.run_due_once())
    assert env.channel.sent == []
    assert all(f.baseline_done for f in env.store.feeds_of(p.id))
    assert env.store.known_keys(p.id, "posts") == {"posts:1", "posts:2"}


def test_new_post_notified_once(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:1")])
    run(env.svc.run_due_once())
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:2", hours_after_start=2), entry("posts:1")])
    later(env)
    run(env.svc.run_due_once())
    later(env)
    run(env.svc.run_due_once())
    assert [n.title for n in env.channel.sent] == ["@zeynep · TikTok"]
    assert env.channel.sent[0].click_url == "https://e/posts:2"


def test_more_than_three_new_items_one_summary(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    env.fetcher.set("tiktok", "zeynep", "stories", [entry(f"stories:{n}", "stories", 2) for n in range(5)])
    later(env)
    run(env.svc.run_due_once())
    assert env.channel.bodies == ["5 yeni story"]


def test_three_new_items_sent_one_by_one(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    env.fetcher.set("tiktok", "zeynep", "posts", [entry(f"posts:{n}", hours_after_start=2) for n in range(3)])
    later(env)
    run(env.svc.run_due_once())
    assert len(env.channel.sent) == 3


def test_missing_required_cookie_skips_fetch_and_marks_login(env) -> None:
    p = env.svc.add_profile("https://www.instagram.com/ayse/")
    run(env.svc.run_due_once())
    assert ("instagram", "ayse", "stories", False) not in env.fetcher.calls
    assert ("instagram", "ayse", "stories", True) not in env.fetcher.calls
    stories = [f for f in env.store.feeds_of(p.id) if f.kind == "stories"][0]
    assert stories.needs_login and stories.failures == 0
    assert env.svc.feed_status(stories, paused=False) == "login_required"
    posts = [f for f in env.store.feeds_of(p.id) if f.kind == "posts"][0]
    assert env.svc.feed_status(posts, paused=False) == "ok"


def test_required_cookie_used_when_present(env) -> None:
    env.cookie("instagram")
    env.svc.add_profile("https://www.instagram.com/ayse/")
    run(env.svc.run_due_once())
    assert ("instagram", "ayse", "stories", True) in env.fetcher.calls
    assert ("instagram", "ayse", "stories", False) not in env.fetcher.calls


def test_x_and_tiktok_never_get_a_cookie(env) -> None:
    for platform in ("x", "tiktok"):
        env.cookie(platform)
    x = env.svc.add_profile("https://x.com/mehmet")
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.fetcher.set("x", "mehmet", "posts", FeedFetchError("login required", auth=True))
    env.fetcher.set("tiktok", "zeynep", "posts", FeedFetchError("login required", auth=True))
    run(env.svc.run_due_once())
    assert len(env.fetcher.calls) == 5 and not any(used for *_, used in env.fetcher.calls)
    feed = _posts_feed(env, x)
    assert feed.failures == 1 and not feed.needs_login
    assert feed.next_check_at == (START + timedelta(minutes=10)).isoformat(timespec="seconds")
    assert env.svc.feed_status(feed, paused=False) == "error"
    assert (env.settings.watch_cookies_dir / "x.txt").is_file()


def test_blocked_tiktok_stories_send_no_alert_and_hide_none(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.fetcher.set("tiktok", "zeynep", "stories", FeedFetchError("login required", auth=True))
    for _ in range(4):
        run(env.svc.run_due_once())
        later(env, 7)
    assert env.channel.sent == []
    assert env.svc.feed_status(_posts_feed(env, p), paused=False) == "ok"
    env.fetcher.set("tiktok", "zeynep", "posts", FeedFetchError("profil bulunamadı", auth=False))
    for _ in range(3):
        run(env.svc.run_due_once())
        later(env, 7)
    assert env.channel.bodies == ["@zeynep (TikTok) kontrol edilemiyor: profil bulunamadı"]
    env.fetcher.set("tiktok", "zeynep", "stories", [])
    run(env.svc.run_due_once())
    assert len(env.channel.sent) == 1  # the stories never had an alert to take back


def _old_x_feed(env, user="mehmet", **values):
    """An X feed as the version that asked for an X cookie left it."""
    p = env.svc.add_profile(f"https://x.com/{user}")
    fields = dict(now="2026-12-22T09:00:00+00:00", next_check_at="2026-12-22T16:00:00+00:00", failures=0,
                  last_error=None, last_error_auth=False, needs_login=False, error_notified=False,
                  baseline_done=False, success=False)
    env.store.save_check(_posts_feed(env, p).id, **{**fields, **values})
    return p


def test_x_feed_waiting_for_a_login_starts_after_the_update(env) -> None:
    p = _old_x_feed(env, needs_login=True)
    assert env.svc.feed_status(_posts_feed(env, p), paused=False) == "waiting"

    async def go():
        await env.svc.start()
        await env.svc.stop()

    run(go())
    assert _posts_feed(env, p).next_check_at == (START + timedelta(seconds=120)).isoformat(timespec="seconds")


def test_x_feeds_with_an_old_cookie_alert_recover_once(env) -> None:
    for user in ("mehmet", "ali", "can"):
        _old_x_feed(env, user, failures=3, last_error="401", last_error_auth=True, error_notified=True,
                    baseline_done=True)
    later(env, 7)
    run(env.svc.run_due_once())
    assert env.channel.bodies == ["X hesapları yeniden kontrol edilebiliyor"]


@pytest.mark.parametrize("reason,auth", [("login required", True), ("HTTP 429 Too Many Requests", False)])
def test_x_refusing_visitors_is_one_alert_and_one_recovery(env, reason, auth) -> None:
    users = ("a", "b", "c")
    for user in users:
        env.svc.add_profile(f"https://x.com/{user}")
    run(env.svc.run_due_once())
    for user in users:
        env.fetcher.set("x", user, "posts", FeedFetchError(reason, auth=auth))
    for _ in range(4):
        later(env, 7)
        run(env.svc.run_due_once())
    assert env.channel.bodies == ["X hesapları girişsiz kontrol edilemiyor (ör. @a)"]
    for user in users:
        env.fetcher.set("x", user, "posts", [])
    later(env, 7)
    run(env.svc.run_due_once())
    assert env.channel.bodies[1:] == ["X hesapları yeniden kontrol edilebiliyor"]


def test_a_private_account_does_not_hide_a_block_of_the_others(env) -> None:
    env.svc.add_profile("https://x.com/gizli")
    env.svc.add_profile("https://x.com/acik")
    env.fetcher.set("x", "gizli", "posts", FeedFetchError("Protected Tweet", auth=True))
    for _ in range(4):
        run(env.svc.run_due_once())
        later(env, 7)
    assert env.channel.bodies == ["X hesapları girişsiz kontrol edilemiyor (ör. @gizli)"]
    env.fetcher.set("x", "acik", "posts", FeedFetchError("login required", auth=True))
    for _ in range(4):
        run(env.svc.run_due_once())
        later(env, 7)
    assert env.channel.bodies[1:] == ["X hesapları girişsiz kontrol edilemiyor (ör. @acik)"]


def test_a_restart_keeps_the_backoff_of_a_refused_x_feed(env) -> None:
    p = env.svc.add_profile("https://x.com/mehmet")
    env.fetcher.set("x", "mehmet", "posts", FeedFetchError("login required", auth=True))
    run(env.svc.run_due_once())
    before = _posts_feed(env, p).next_check_at

    async def go():
        await env.svc.start()
        await env.svc.stop()

    run(go())
    assert _posts_feed(env, p).next_check_at == before


def test_optional_cookie_retry_on_auth(env) -> None:
    env.cookie("instagram")
    p = env.svc.add_profile("https://www.instagram.com/ayse/")
    env.fetcher.set("instagram", "ayse", "posts", FeedFetchError("login required", auth=True))
    env.fetcher.set("instagram", "ayse", "posts", [entry("posts:1")], cookie=True)
    run(env.svc.run_due_once())
    assert env.fetcher.calls[:2] == [("instagram", "ayse", "posts", False), ("instagram", "ayse", "posts", True)]
    assert env.store.known_keys(p.id, "posts") == {"posts:1"}


def test_auth_without_cookie_sets_needs_login_not_failure(env) -> None:
    p = env.svc.add_profile("https://www.instagram.com/ayse/")
    env.fetcher.set("instagram", "ayse", "posts", FeedFetchError("login required", auth=True))
    for _ in range(4):
        run(env.svc.run_due_once())
        later(env)
    posts = [f for f in env.store.feeds_of(p.id) if f.kind == "posts"][0]
    assert posts.needs_login and posts.failures == 0 and not posts.baseline_done
    assert env.channel.sent == []


def test_third_failure_notifies_once_then_recovers(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.fetcher.set("tiktok", "zeynep", "posts", FeedFetchError("profil bulunamadı", auth=False))
    for _ in range(4):
        run(env.svc.run_due_once())
        later(env, 7)
    assert env.channel.bodies == ["@zeynep (TikTok) kontrol edilemiyor: profil bulunamadı"]
    env.fetcher.set("tiktok", "zeynep", "posts", [])
    run(env.svc.run_due_once())
    assert env.channel.bodies[-1] == "@zeynep (TikTok) tekrar çalışıyor"


def test_auth_failures_one_alert_per_platform(env) -> None:
    env.cookie("instagram")
    env.svc.add_profile("https://www.instagram.com/a/")
    env.svc.add_profile("https://www.instagram.com/b/")
    for user in ("a", "b"):
        env.fetcher.set("instagram", user, "stories", FeedFetchError("HTTP 401 unauthorized", auth=True), cookie=True)
    for _ in range(4):
        run(env.svc.run_due_once())
        later(env, 7)
    assert env.channel.bodies == ["Instagram cookie'si geçersiz olabilir: config/cookies/watch/instagram.txt"]
    env.fetcher.set("instagram", "a", "stories", [], cookie=True)
    run(env.svc.run_due_once())
    assert len(env.channel.sent) == 1  # b is still failing
    env.fetcher.set("instagram", "b", "stories", [], cookie=True)
    later(env, 7)
    run(env.svc.run_due_once())
    assert env.channel.bodies[-1] == "Instagram cookie'si yeniden çalışıyor"


def test_channel_failure_keeps_pending_then_delivers(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    env.channel.fail = True
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:9", hours_after_start=2)])
    later(env)
    run(env.svc.run_due_once())
    assert [i.key for i in env.store.pending_items()] == ["posts:9"]
    env.channel.fail = False
    run(env.svc.deliver_pending())
    assert env.store.pending_items() == [] and len(env.channel.sent) == 1


def test_one_channel_enough(env) -> None:
    good = FakeChannel("telegram")
    svc = env.make([FakeChannel("ntfy", fail=True), good])
    svc.add_profile("https://www.tiktok.com/@zeynep")
    run(svc.run_due_once())
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:9", hours_after_start=2)])
    later(env)
    run(svc.run_due_once())
    assert env.store.pending_items() == [] and len(good.sent) == 1


def test_pending_dropped_after_24h(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    env.channel.fail = True
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:9", hours_after_start=2)])
    later(env)
    run(env.svc.run_due_once())
    env.channel.fail = False
    later(env, 25)
    run(env.svc.deliver_pending())
    assert env.store.pending_items() == [] and env.channel.sent == []


def test_no_channels_items_logged_not_pending(env) -> None:
    svc = env.make([])
    p = svc.add_profile("https://www.tiktok.com/@zeynep")
    run(svc.run_due_once())
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:9", hours_after_start=2)])
    later(env)
    run(svc.run_due_once())
    assert env.store.pending_items() == []
    assert [(i.key, i.state) for i in env.store.recent_items(p.id, 20)] == [("posts:9", "logged")]


def test_profile_deleted_during_check_is_ignored(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())

    def delete_then_answer():
        env.store.delete_profile(p.id)
        return [entry("posts:9", hours_after_start=2)]

    env.fetcher.set("tiktok", "zeynep", "posts", delete_then_answer)
    later(env)
    run(env.svc.run_due_once())
    assert env.channel.sent == [] and env.store.pending_items() == []


def test_paused_profile_not_checked(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.store.set_paused(p.id, True)
    run(env.svc.run_due_once())
    assert env.fetcher.calls == []


def test_request_check_rate_limited_2_minutes(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    assert env.svc.request_check(p.id) is True
    assert len(env.store.due_feeds(env.clock().isoformat(timespec="seconds"))) == 3
    env.clock.advance(seconds=90)
    assert env.svc.request_check(p.id) is False
    env.clock.advance(seconds=31)
    assert env.svc.request_check(p.id) is True


def test_start_delays_existing_feeds_120s(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")

    async def go():
        await env.svc.start()
        await env.svc.stop()

    run(go())
    expected = (START + timedelta(seconds=120)).isoformat(timespec="seconds")
    assert {f.next_check_at for f in env.store.feeds_of(p.id)} == {expected}


def test_start_does_nothing_when_disabled(env, tmp_path) -> None:
    from dataclasses import replace

    svc = WatchService(replace(env.settings, watch_enabled=False), env.store, env.fetcher, [], clock=env.clock)
    p = svc.add_profile("https://www.tiktok.com/@zeynep")
    run(svc.start())
    assert {f.next_check_at for f in env.store.feeds_of(p.id)} == {START.isoformat(timespec="seconds")}


def test_backoff_schedule_after_failures(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.fetcher.set("tiktok", "zeynep", "posts", FeedFetchError("boom", auth=False))
    run(env.svc.run_due_once())
    posts = [f for f in env.store.feeds_of(p.id) if f.kind == "posts"][0]
    assert posts.failures == 1
    assert posts.next_check_at == (START + timedelta(minutes=90)).isoformat(timespec="seconds")
    assert env.svc.feed_status(posts, paused=False) == "error"
    assert env.svc.feed_status(posts, paused=True) == "paused"


def test_send_test_reports_channels(env) -> None:
    svc = env.make([FakeChannel("ntfy"), FakeChannel("telegram", fail=True)])
    results = svc.send_test()
    assert results["ntfy"] is None and results["telegram"]


def test_feed_error_inside_check_is_isolated_and_rescheduled(env, monkeypatch) -> None:
    a = env.svc.add_profile("https://x.com/a")
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    real = env.svc._succeeded

    async def boom(feed, profile, entries, now):
        if feed.platform == "x":
            raise RuntimeError("bug")
        await real(feed, profile, entries, now)

    monkeypatch.setattr(env.svc, "_succeeded", boom)
    run(env.svc.run_due_once())
    assert ("tiktok", "zeynep", "posts", False) in env.fetcher.calls
    assert all(feed.next_check_at > START.isoformat(timespec="seconds") for feed in env.store.feeds_of(a.id))


def test_two_feed_profile_sends_one_alert_and_one_recovery(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    for kind in ("posts", "stories"):
        env.fetcher.set("tiktok", "zeynep", kind, FeedFetchError("profil bulunamadı", auth=False))
    for _ in range(4):
        run(env.svc.run_due_once())
        later(env, 7)
    assert env.channel.bodies == ["@zeynep (TikTok) kontrol edilemiyor: profil bulunamadı"]
    for kind in ("posts", "stories"):
        env.fetcher.set("tiktok", "zeynep", kind, [])
    run(env.svc.run_due_once())
    assert env.channel.bodies[1:] == ["@zeynep (TikTok) tekrar çalışıyor"]


def test_working_feed_blocked_without_cookie_counts_as_failure(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())  # worked once
    env.fetcher.set("tiktok", "zeynep", "posts", FeedFetchError("HTTP 403 Forbidden", auth=True))
    for _ in range(4):
        later(env, 7)
        run(env.svc.run_due_once())
    posts = [f for f in env.store.feeds_of(p.id) if f.kind == "posts"][0]
    assert env.svc.feed_status(posts, paused=False) == "error" and posts.failures == 4
    assert len(env.channel.sent) == 1 and "kontrol edilemiyor" in env.channel.bodies[0]


def test_rate_limit_does_not_retry_with_cookie(env) -> None:
    env.cookie("instagram")
    p = env.svc.add_profile("https://www.instagram.com/ayse/")
    env.fetcher.set("instagram", "ayse", "posts", FeedFetchError("HTTP 429 Too Many Requests", auth=True))
    run(env.svc.run_due_once())
    assert ("instagram", "ayse", "posts", True) not in env.fetcher.calls
    posts = [f for f in env.store.feeds_of(p.id) if f.kind == "posts"][0]
    assert posts.failures == 1


# Settings changed on the web page while the service runs


async def until(condition, tries: int = 200) -> None:
    for _ in range(tries):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("did not happen")


def changed(env, **values):
    from dataclasses import replace

    return replace(env.svc.settings, **values)


def test_apply_uses_the_new_channels(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    other = FakeChannel("telegram")
    run(env.svc.apply(changed(env, watch_enabled=False), [other]))
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:9", hours_after_start=2)])
    later(env)
    run(env.svc.check_feed(env.store.feeds_of(1)[0]))
    run(env.svc.deliver_pending())
    assert env.channel.sent == [] and len(other.sent) == 1
    assert env.svc.channel_names == ["telegram"]


def test_shorter_interval_pulls_checks_in(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())

    async def go():
        await env.svc.apply(changed(env, watch_interval_minutes=15), [env.channel])
        await env.svc.stop()

    run(go())
    limit = (START + timedelta(minutes=15)).isoformat(timespec="seconds")
    assert {f.next_check_at for f in env.store.feeds_of(p.id) if f.kind != "avatar"} == {limit}


ALL_PROFILES = (
    "https://x.com/ornek", "https://www.youtube.com/@ornek", "https://www.tiktok.com/@zeynep", "https://www.instagram.com/ayse/",
)


def waits(env) -> dict[tuple[str, str], float]:
    """Minutes until the next check of every feed but the photos."""
    return {
        (f.platform, f.kind): (datetime.fromisoformat(f.next_check_at) - env.clock.now).total_seconds() / 60
        for p in env.store.list_profiles() for f in env.store.feeds_of(p.id) if f.kind != "avatar"
    }


def test_only_x_and_youtube_are_checked_at_the_fast_interval(env) -> None:
    env.cookie("instagram")
    for url in ALL_PROFILES:
        env.svc.add_profile(url)
    run(env.svc.run_due_once())
    fast = {key: wait for key, wait in waits(env).items() if wait < 10}
    slow = {key: wait for key, wait in waits(env).items() if wait >= 10}
    assert set(fast) == {("x", "posts"), ("youtube", "posts")}
    assert all(4.5 <= wait <= 5.5 for wait in fast.values())
    assert set(slow) == {("tiktok", "posts"), ("tiktok", "stories"), ("instagram", "posts"), ("instagram", "stories")}
    assert all(40.5 <= wait <= 49.5 for wait in slow.values())


def test_the_fast_interval_leaves_the_profile_photo_alone(env) -> None:
    p = env.svc.add_profile("https://x.com/ornek")
    run(env.svc.run_due_once())
    [avatar] = [f for f in env.store.feeds_of(p.id) if f.kind == "avatar"]
    assert datetime.fromisoformat(avatar.next_check_at) - START > timedelta(hours=10)


def test_a_failing_fast_feed_still_backs_off(env) -> None:
    env.svc.add_profile("https://x.com/ornek")
    env.fetcher.set("x", "ornek", "posts", FeedFetchError("HTTP 500", auth=False))
    seen = []
    for _ in range(3):
        run(env.svc.run_due_once())
        seen.append(waits(env)[("x", "posts")])
        env.clock.advance(minutes=seen[-1])
    assert seen == [10, 20, 40]


@pytest.mark.parametrize("change,moved,limit", [
    ({"watch_fast_interval_minutes": 5}, {"x", "youtube"}, 5),
    ({"watch_interval_minutes": 15}, {"tiktok", "instagram"}, 15),
])
def test_a_shorter_interval_pulls_in_only_its_own_platforms(env, change, moved, limit) -> None:
    env.svc.settings = changed(env, watch_fast_interval_minutes=60)
    env.cookie("instagram")
    for url in ALL_PROFILES:
        env.svc.add_profile(url)
    run(env.svc.run_due_once())
    before = waits(env)

    async def go():
        await env.svc.apply(changed(env, **change), [env.channel])
        await env.svc.stop()

    run(go())
    for (platform, kind), wait in waits(env).items():
        assert wait == (limit if platform in moved else before[(platform, kind)])


def test_disable_lets_the_running_check_finish_and_stops(env) -> None:
    import threading

    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(5)
        return [entry("posts:1")]

    env.fetcher.set("tiktok", "zeynep", "posts", slow)

    async def go():
        await env.svc.start()
        env.store.reschedule_profile(p.id, START.isoformat(timespec="seconds"))
        env.svc._wake.set()
        await until(started.is_set)
        await env.svc.apply(changed(env, watch_enabled=False), [env.channel])
        release.set()
        await until(env.svc._task.done)

    run(go())
    posts, *others = env.store.feeds_of(p.id)
    assert posts.baseline_done and env.store.known_keys(p.id, "posts") == {"posts:1"}
    assert not any(feed.baseline_done for feed in others)
    assert [kind for _, _, kind, _ in env.fetcher.calls] == ["posts"]


def test_disable_then_enable_keeps_one_loop_and_one_notification(env) -> None:
    import threading

    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(5)
        return [entry("posts:9", hours_after_start=2)]

    env.fetcher.set("tiktok", "zeynep", "posts", slow)

    async def go():
        await env.svc.start()
        task = env.svc._task
        env.store.reschedule_profile(p.id, START.isoformat(timespec="seconds"))
        env.svc._wake.set()
        await until(started.is_set)
        await env.svc.apply(changed(env, watch_enabled=False), [env.channel])
        await env.svc.apply(changed(env, watch_enabled=True), [env.channel])
        assert env.svc._task is task
        release.set()
        await until(lambda: env.channel.sent)
        await asyncio.sleep(0.05)
        assert not task.done()
        await env.svc.stop()

    run(go())
    assert len(env.channel.sent) == 1


def test_enable_when_started_disabled(env) -> None:
    async def go():
        await env.svc.apply(changed(env, watch_enabled=False), [])
        await env.svc.start()
        assert env.svc._task is None
        await env.svc.apply(changed(env, watch_enabled=True), [])
        assert not env.svc._task.done()
        await env.svc.stop()

    run(go())


def test_cookie_changed_makes_waiting_feeds_due(env) -> None:
    p = env.svc.add_profile("https://www.instagram.com/ayse/")
    run(env.svc.run_due_once())
    env.svc.cookie_changed("x")
    assert env.store.due_feeds(START.isoformat(timespec="seconds")) == []
    env.svc.cookie_changed("instagram")
    assert [f.kind for f in env.store.due_feeds(START.isoformat(timespec="seconds"))] == ["stories"]
    assert env.svc._wake.is_set() and p.username == "ayse"


# Platform switches


def _posts_feed(env, profile):
    return [f for f in env.store.feeds_of(profile.id) if f.kind == "posts"][0]


def test_switched_off_platform_is_not_checked(env) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    env.svc.set_platform("tiktok", False)
    run(env.svc.run_due_once())
    assert env.fetcher.calls == []
    assert env.svc.feed_status(_posts_feed(env, p), paused=False) == "off"
    assert env.svc.feed_status(_posts_feed(env, p), paused=True) == "paused"
    env.svc.set_platform("tiktok", True)
    assert env.svc._wake.is_set()
    run(env.svc.run_due_once())
    assert ("tiktok", "zeynep", "posts", False) in env.fetcher.calls


@pytest.mark.parametrize("error", [None, FeedFetchError("boom", auth=False)])
def test_switching_off_during_a_check_discards_it(env, error) -> None:
    p = env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    before = _posts_feed(env, p)

    def switch_off_then_answer():
        env.svc.set_platform("tiktok", False)
        return error or [entry("posts:9", hours_after_start=2)]

    env.fetcher.set("tiktok", "zeynep", "posts", switch_off_then_answer)
    later(env)
    run(env.svc.run_due_once())
    assert env.channel.sent == [] and env.store.known_keys(p.id, "posts") == set()
    assert _posts_feed(env, p) == before


def test_switching_off_drops_what_was_waiting_to_be_sent(env) -> None:
    env.svc.add_profile("https://www.tiktok.com/@zeynep")
    run(env.svc.run_due_once())
    env.channel.fail = True
    env.fetcher.set("tiktok", "zeynep", "posts", [entry("posts:9", hours_after_start=2)])
    later(env)
    run(env.svc.run_due_once())
    assert len(env.store.pending_items()) == 1
    env.channel.fail = False
    env.svc.set_platform("tiktok", False)
    env.svc.set_platform("tiktok", True)
    run(env.svc.deliver_pending())
    assert env.channel.sent == []


@pytest.mark.parametrize("users,count", [(("a", "b", "c"), 1), (("a",), 3), (("a", "b"), 5)])
def test_switching_off_stops_a_batch_being_sent(env, users, count) -> None:
    for user in users:
        env.svc.add_profile(f"https://www.tiktok.com/@{user}")
    run(env.svc.run_due_once())
    for user in users:
        env.fetcher.set("tiktok", user, "posts", [entry(f"posts:{user}{n}", hours_after_start=2) for n in range(count)])
    send = env.channel.send

    def send_then_switch_off(notification) -> None:
        send(notification)
        env.svc.set_platform("tiktok", False)

    env.channel.send = send_then_switch_off
    later(env)
    run(env.svc.run_due_once())
    assert len(env.channel.sent) == 1
    assert env.store.pending_items() == []


@pytest.mark.parametrize("cookie", [False, True])
def test_switching_off_during_a_refused_instagram_check_ends_it(env, cookie) -> None:
    if cookie:
        env.cookie("instagram")
    p = env.svc.add_profile("https://www.instagram.com/ayse/")
    before = _posts_feed(env, p)

    def switch_off_then_refuse():
        env.svc.set_platform("instagram", False)
        return FeedFetchError("login required", auth=True)

    env.fetcher.set("instagram", "ayse", "posts", switch_off_then_refuse)
    run(env.svc.run_due_once())
    assert env.fetcher.calls == [("instagram", "ayse", "posts", False)]
    assert _posts_feed(env, p) == before
