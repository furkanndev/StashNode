"""SQLite store for profile watch."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.watch.profiles import ProfileRef
from app.watch.store import DuplicateProfileError, NewItem, WatchStore

NOW = "2026-12-22T10:00:00+00:00"
LATER = "2026-12-22T11:00:00+00:00"


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _item(key: str, kind: str = "posts") -> NewItem:
    return NewItem(key=key, kind=kind, url=f"https://e/{key}", caption=None, thumbnail=None, item_date=None)


@pytest.fixture
def store(tmp_path: Path):
    s = WatchStore(tmp_path / "db.sqlite")
    yield s
    s.close()


def _save(store: WatchStore, feed_id: int, **overrides):
    values = dict(
        now=NOW, next_check_at=LATER, failures=0, last_error=None, last_error_auth=False,
        needs_login=False, error_notified=False, baseline_done=True, success=True,
    )
    values.update(overrides)
    return store.save_check(feed_id, **values)


def test_add_profile_creates_feeds_due_now(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("instagram", "ayse"), NOW)
    assert (p.platform, p.username, p.added_at, p.paused) == ("instagram", "ayse", NOW, False)
    feeds = store.feeds_of(p.id)
    assert [f.kind for f in feeds] == ["posts", "stories"]
    assert all(f.platform == "instagram" and f.username == "ayse" and f.profile_added_at == NOW for f in feeds)
    assert not any(f.baseline_done for f in feeds)
    assert [f.kind for f in store.due_feeds(NOW)] == ["posts", "stories"]
    assert [x.username for x in store.list_profiles()] == ["ayse"]


def test_duplicate_profile_rejected(store: WatchStore) -> None:
    store.add_profile(ProfileRef("x", "mehmet"), NOW)
    with pytest.raises(DuplicateProfileError):
        store.add_profile(ProfileRef("x", "mehmet"), NOW)
    store.add_profile(ProfileRef("tiktok", "mehmet"), NOW)  # other platform is fine


def test_paused_profile_not_due(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    assert store.set_paused(p.id, True).paused is True
    assert store.due_feeds(NOW) == []
    store.set_paused(p.id, False)
    assert len(store.due_feeds(NOW)) == 3
    assert store.set_paused(999, True) is None


def test_due_feeds_respects_next_check_and_order(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("x", "m"), NOW)
    posts, avatar = store.feeds_of(p.id)
    _save(store, posts.id, next_check_at=LATER)
    _save(store, avatar.id, next_check_at="2026-12-22T10:30:00+00:00")
    assert store.due_feeds(NOW) == []
    assert [f.id for f in store.due_feeds(LATER)] == [avatar.id, posts.id]


def test_delay_feeds_until_only_moves_earlier(store: WatchStore) -> None:
    a = store.add_profile(ProfileRef("x", "a"), NOW)
    b = store.add_profile(ProfileRef("x", "b"), NOW)
    far = "2026-12-23T00:00:00+00:00"
    _save(store, store.feeds_of(b.id)[0].id, next_check_at=far)
    store.delay_feeds_until(LATER)
    assert store.feeds_of(a.id)[0].next_check_at == LATER
    assert store.feeds_of(b.id)[0].next_check_at == far


def test_reschedule_profile(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    for f in store.feeds_of(p.id):
        _save(store, f.id, next_check_at="2026-12-23T00:00:00+00:00")
    store.reschedule_profile(p.id, NOW)
    assert len(store.due_feeds(NOW)) == 3


def test_save_check_updates_feed(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("x", "m"), NOW)
    feed, _avatar = store.feeds_of(p.id)
    saved = _save(store, feed.id, failures=2, last_error="boom", last_error_auth=True,
                  error_notified=True, success=False, baseline_done=False)
    assert (saved.failures, saved.last_error, saved.last_error_auth, saved.error_notified) == (2, "boom", True, True)
    assert saved.last_checked_at == NOW and saved.last_success_at is None
    ok = _save(store, feed.id, now=LATER)
    assert ok.last_success_at == LATER and ok.baseline_done and ok.failures == 0
    assert store.get_feed(feed.id) == ok


def test_items_dedup_and_known_keys(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("instagram", "ayse"), NOW)
    added = store.add_items(p.id, [_item("posts:1"), _item("posts:1")], "silent", NOW)
    assert len(added) == 1
    assert store.add_items(p.id, [_item("posts:1")], "pending", NOW) == []
    store.add_items(p.id, [_item("stories:5", "stories")], "pending", NOW)
    assert store.known_keys(p.id, "posts") == {"posts:1"}
    assert store.known_keys(p.id, "stories") == {"stories:5"}


def test_pending_and_set_state(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    items = store.add_items(p.id, [_item("posts:1"), _item("posts:2")], "pending", NOW)
    assert [i.key for i in store.pending_items()] == ["posts:1", "posts:2"]
    store.set_state([items[0].id], "notified", LATER)
    assert [i.key for i in store.pending_items()] == ["posts:2"]
    recent = store.recent_items(p.id, 20)
    assert [(i.key, i.state) for i in recent] == [("posts:2", "pending"), ("posts:1", "notified")]
    assert recent[1].notified_at == LATER


def test_recent_items_excludes_silent(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    store.add_items(p.id, [_item("posts:1")], "silent", NOW)
    store.add_items(p.id, [_item("posts:2")], "logged", NOW)
    assert [i.key for i in store.recent_items(p.id, 20)] == ["posts:2"]


def test_pending_survives_reopen(tmp_path: Path) -> None:
    s1 = WatchStore(tmp_path / "db.sqlite")
    p = s1.add_profile(ProfileRef("tiktok", "z"), NOW)
    s1.add_items(p.id, [_item("posts:1")], "pending", NOW)
    s1.close()
    s2 = WatchStore(tmp_path / "db.sqlite")
    assert [i.key for i in s2.pending_items()] == ["posts:1"]
    s2.close()


def test_save_check_and_add_items_on_deleted_profile_are_noops(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    feed = store.feeds_of(p.id)[0]
    assert store.delete_profile(p.id) is True
    assert _save(store, feed.id) is None
    assert store.add_items(p.id, [_item("posts:1")], "pending", NOW) == []
    assert store.delete_profile(p.id) is False


def test_delete_profile_removes_feeds_and_items(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    store.add_items(p.id, [_item("posts:1")], "pending", NOW)
    store.delete_profile(p.id)
    assert store.get_profile(p.id) is None
    assert store.feeds_of(p.id) == []
    assert store.pending_items() == []


def test_prune_stories_after_7_days_and_posts_keep_200(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("instagram", "ayse"), NOW)
    now = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
    store.add_items(p.id, [_item("stories:old", "stories")], "notified", _iso(now - timedelta(days=8)))
    store.add_items(p.id, [_item("stories:new", "stories")], "notified", _iso(now - timedelta(days=6)))
    for n in range(205):
        store.add_items(p.id, [_item(f"posts:{n}")], "silent", _iso(now - timedelta(minutes=205 - n)))
    store.prune(now)
    assert store.known_keys(p.id, "stories") == {"stories:new"}
    posts = store.known_keys(p.id, "posts")
    assert len(posts) == 200 and "posts:4" not in posts and "posts:5" in posts and "posts:204" in posts


def test_items_after_skips_silent_and_dropped(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    store.add_items(p.id, [_item("posts:1")], "silent", NOW)
    [a] = store.add_items(p.id, [_item("posts:2")], "pending", NOW)
    [b] = store.add_items(p.id, [_item("posts:3")], "notified", NOW)
    [c] = store.add_items(p.id, [_item("posts:4")], "logged", NOW)
    [d] = store.add_items(p.id, [_item("posts:5")], "pending", NOW)
    store.set_state([d.id], "dropped", None)
    assert [i.key for i in store.items_after(0, 50)] == ["posts:2", "posts:3", "posts:4"]
    assert [i.key for i in store.items_after(a.id, 50)] == ["posts:3", "posts:4"]
    assert [i.key for i in store.items_after(0, 2)] == ["posts:2", "posts:3"]
    assert c.id > b.id > a.id


def test_max_item_id(store: WatchStore) -> None:
    assert store.max_item_id() == 0
    p = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    [item] = store.add_items(p.id, [_item("posts:1")], "silent", NOW)
    assert store.max_item_id() == item.id


def test_cap_next_checks_leaves_backoff_alone(store: WatchStore) -> None:
    p = store.add_profile(ProfileRef("instagram", "ayse"), NOW)
    fine, failing = store.feeds_of(p.id)
    far = "2026-12-23T00:00:00+00:00"
    _save(store, fine.id, next_check_at=far)
    _save(store, failing.id, next_check_at=far, failures=2, success=False)
    store.cap_next_checks("instagram", LATER)
    assert [f.next_check_at for f in store.feeds_of(p.id)] == [LATER, far]
    store.cap_next_checks("instagram", far)  # never pushes a check back
    assert store.feeds_of(p.id)[0].next_check_at == LATER


def test_recheck_login_only_touches_waiting_feeds_of_the_platform(store: WatchStore) -> None:
    insta = store.add_profile(ProfileRef("instagram", "ayse"), NOW)
    x = store.add_profile(ProfileRef("x", "m"), NOW)
    posts, stories = store.feeds_of(insta.id)
    _save(store, posts.id)
    _save(store, stories.id, needs_login=True, success=False)
    for feed in store.feeds_of(x.id):
        _save(store, feed.id, needs_login=True, success=False)
    store.recheck_login("instagram", NOW)
    assert [f.id for f in store.due_feeds(NOW)] == [stories.id]
    _save(store, posts.id, last_error_auth=True, failures=3, success=False)
    store.recheck_login("instagram", NOW)
    assert {f.id for f in store.due_feeds(NOW)} == {posts.id, stories.id}


def test_switched_off_platform_is_neither_due_nor_waited_for(store: WatchStore) -> None:
    store.add_profile(ProfileRef("x", "m"), NOW)
    tiktok = store.add_profile(ProfileRef("tiktok", "z"), LATER)
    assert {f.platform for f in store.due_feeds(LATER, frozenset({"x"}))} == {"tiktok"}
    # Its overdue feed must not wake the loop every second either.
    assert store.next_due_at(frozenset({"x"})) == LATER
    assert store.next_due_at(frozenset({"x", "tiktok"})) is None
    assert store.next_due_at() == NOW and tiktok.platform == "tiktok"


def test_drop_pending_only_touches_the_platform(store: WatchStore) -> None:
    x = store.add_profile(ProfileRef("x", "m"), NOW)
    tiktok = store.add_profile(ProfileRef("tiktok", "z"), NOW)
    store.add_items(x.id, [_item("posts:1")], "pending", NOW)
    store.add_items(x.id, [_item("posts:2")], "notified", NOW)
    store.add_items(tiktok.id, [_item("posts:3")], "pending", NOW)
    store.drop_pending("x")
    assert {i.key: i.state for i in store.recent_items(x.id, 9)} == {"posts:1": "dropped", "posts:2": "notified"}
    assert [i.key for i in store.pending_items()] == ["posts:3"]
