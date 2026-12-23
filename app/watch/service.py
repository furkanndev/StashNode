"""The profile watch loop: checks feeds, records new items and sends notifications."""

from __future__ import annotations

import asyncio
import logging
import random
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Awaitable, Callable, Literal

from app.config import Settings
from app.downloader import find_cookie_file
from app.watch.avatar import AVATAR_INTERVAL, same_avatar
from app.watch.detect import SUMMARY_THRESHOLD, Classified, FeedEntry, classify, next_check_at
from app.watch.fetch import FeedFetchError, Fetcher, is_rate_limit
from app.watch.notify import (
    Channel,
    Notification,
    auth_notification,
    auth_recovered_notification,
    deliver,
    failing_notification,
    item_notification,
    readable_notification,
    recovered_notification,
    refused_notification,
    summary_notification,
    test_notification,
)
from app.watch.profiles import (
    COOKIE_PLATFORMS,
    FAST_PLATFORMS,
    WATCHED_PLATFORMS,
    Platform,
    feed_requires_cookie,
    parse_profile_url,
)
from app.watch.store import Feed, NewItem, Profile, WatchStore

logger = logging.getLogger("stashnode.watch")

FeedStatus = Literal["paused", "off", "login_required", "error", "waiting", "ok"]

STARTUP_DELAY = timedelta(seconds=120)
MANUAL_CHECK_GAP = timedelta(minutes=2)
PENDING_TTL = timedelta(hours=24)
PRUNE_EVERY = timedelta(hours=1)
FAILURES_BEFORE_ALERT = 3
GAP_SECONDS = (20.0, 60.0)
MAX_IDLE_SECONDS = 60.0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _interval_minutes(settings: Settings, platform: Platform) -> int:
    return settings.watch_fast_interval_minutes if platform in FAST_PLATFORMS else settings.watch_interval_minutes


def _new_item(entry: FeedEntry) -> NewItem:
    return NewItem(
        key=entry.key,
        kind=entry.kind,
        url=entry.url,
        caption=entry.caption,
        thumbnail=entry.thumbnail,
        item_date=_iso(entry.date) if entry.date else None,
    )


class WatchService:
    def __init__(
        self,
        settings: Settings,
        store: WatchStore,
        fetcher: Fetcher,
        channels: list[Channel],
        *,
        off: frozenset[str] = frozenset(),
        clock: Callable[[], datetime] = _utcnow,
        rand: random.Random | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings
        self.store = store
        self.fetcher = fetcher
        self.channels = channels
        self.off = off  # platforms switched off
        self._clock = clock
        self._rand = rand or random.Random()
        self._sleep = sleep
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._manual: dict[int, datetime] = {}
        self._last_prune: datetime | None = None

    # Public state

    @property
    def enabled(self) -> bool:
        return self.settings.watch_enabled

    @property
    def channel_names(self) -> list[str]:
        return [channel.name for channel in self.channels]

    def platform_on(self, platform: Platform) -> bool:
        return platform not in self.off

    def cookie_file(self, platform: Platform) -> Path | None:
        return find_cookie_file(platform, self.settings.watch_cookies_dir)

    def cookie_status(self) -> dict[str, bool]:
        return {platform: self.cookie_file(platform) is not None for platform in COOKIE_PLATFORMS}

    def feed_status(self, feed: Feed, paused: bool) -> FeedStatus:
        if paused:
            return "paused"
        if not self.platform_on(feed.platform):
            return "off"
        if feed.needs_login and feed.platform in COOKIE_PLATFORMS:
            return "login_required"
        if feed.failures > 0:
            return "error"
        if not feed.baseline_done:
            return "waiting"
        return "ok"

    # Lifecycle

    async def start(self) -> None:
        if not self.enabled or (self._task is not None and not self._task.done()):
            return
        # Older versions wanted a cookie here; what they left waiting for one is checked again.
        for platform in WATCHED_PLATFORMS:
            if platform not in COOKIE_PLATFORMS:
                self.store.recheck_login(platform, _iso(self._clock()), refused=False)
        # A restart should not fire every check at once.
        self.store.delay_feeds_until(_iso(self._clock() + STARTUP_DELAY))
        self._task = asyncio.create_task(self._loop(), name="stashnode-watch")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def apply(self, settings: Settings, channels: list[Channel]) -> None:
        """Take over new settings while running.

        Switching off does not cancel the task: a notification already sent but not yet recorded
        would be sent again later. The loop ends by itself after the work in hand.
        """
        before, self.settings = self.settings, settings
        self.channels = channels
        for platform in WATCHED_PLATFORMS:
            minutes = _interval_minutes(settings, platform)
            if minutes < _interval_minutes(before, platform):
                self.store.cap_next_checks(platform, _iso(self._clock() + timedelta(minutes=minutes)))
        self._wake.set()
        await self.start()

    async def _loop(self) -> None:
        while self.enabled:
            try:
                await self.run_due_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Profile watch round failed")
            timeout = MAX_IDLE_SECONDS
            next_due = self.store.next_due_at(self.off)
            if next_due is not None:
                wait = (datetime.fromisoformat(next_due) - self._clock()).total_seconds()
                timeout = min(MAX_IDLE_SECONDS, max(1.0, wait))
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    # Commands

    def add_profile(self, raw_url: str) -> Profile:
        profile = self.store.add_profile(parse_profile_url(raw_url), _iso(self._clock()))
        self._wake.set()
        return profile

    def request_check(self, profile_id: int) -> bool:
        now = self._clock()
        last = self._manual.get(profile_id)
        if last is not None and now - last < MANUAL_CHECK_GAP:
            return False
        self._manual[profile_id] = now
        self.store.reschedule_profile(profile_id, _iso(now))
        self._wake.set()
        return True

    def set_platform(self, platform: Platform, enabled: bool) -> None:
        """Switch a platform's checks and notifications on or off; its profiles stay listed."""
        if enabled:
            self.off -= {platform}
        else:
            self.off |= {platform}
            self.store.drop_pending(platform)
        self._wake.set()

    def cookie_changed(self, platform: Platform) -> None:
        """A new watch cookie arrived: feeds waiting for a login are checked now."""
        self.store.recheck_login(platform, _iso(self._clock()))
        self._wake.set()

    def send_test(self) -> dict[str, str | None]:
        return deliver(self.channels, test_notification())

    # One round

    async def run_due_once(self) -> None:
        due = self.store.due_feeds(_iso(self._clock()), self.off)
        for index, feed in enumerate(due):
            if index:
                await self._sleep(self._rand.uniform(*GAP_SECONDS))
                if not self.enabled:
                    break
            current = self.store.get_feed(feed.id)
            profile = self.store.get_profile(feed.profile_id)
            if current is None or profile is None or profile.paused or not self.platform_on(current.platform):
                continue
            try:
                await self.check_feed(current)
            except asyncio.CancelledError:
                raise
            except Exception:
                # One broken feed must not stop the others or be retried in a tight loop.
                logger.exception("Watch check crashed: %s/%s %s", current.platform, current.username, current.kind)
                self._postpone(current)
        await self.deliver_pending()
        now = self._clock()
        if self._last_prune is None or now - self._last_prune >= PRUNE_EVERY:
            self.store.prune(now)
            self._last_prune = now

    async def check_feed(self, feed: Feed) -> None:
        profile = self.store.get_profile(feed.profile_id)
        if profile is None:
            return
        now = self._clock()

        if feed.platform not in COOKIE_PLATFORMS:
            try:
                entries = await self._fetch(feed, None)
            except FeedFetchError as exc:
                refused = exc.auth or is_rate_limit(str(exc))
                await self._failed(feed, profile, FeedFetchError(str(exc), auth=refused), now)
                return
            await self._succeeded(feed, profile, entries, now)
            return

        cookie = self.cookie_file(feed.platform)
        if feed_requires_cookie(feed.platform, feed.kind):
            if cookie is None:
                self._save_needs_login(feed, now)
                return
            try:
                entries = await self._fetch(feed, cookie)
            except FeedFetchError as exc:
                await self._failed(feed, profile, exc, now)
                return
        else:
            try:
                entries = await self._fetch(feed, None)
            except FeedFetchError as exc:
                if not self.platform_on(feed.platform):
                    return  # switched off while this check ran
                if not exc.auth:
                    await self._failed(feed, profile, exc, now)
                    return
                if is_rate_limit(str(exc)):
                    # Throttled: do not put the cookie's account in front of it.
                    await self._failed(feed, profile, FeedFetchError(str(exc), auth=False), now)
                    return
                if cookie is None:
                    if feed.last_success_at is not None:
                        # It worked without a login before, so this is a block, not a missing cookie.
                        await self._failed(feed, profile, FeedFetchError(str(exc), auth=False), now)
                    else:
                        self._save_needs_login(feed, now)
                    return
                try:
                    entries = await self._fetch(feed, cookie)
                except FeedFetchError as retry_exc:
                    await self._failed(feed, profile, retry_exc, now)
                    return

        await self._succeeded(feed, profile, entries, now)

    async def _fetch(self, feed: Feed, cookie: Path | None) -> list[FeedEntry]:
        try:
            return await asyncio.to_thread(self.fetcher, feed.platform, feed.username, feed.kind, cookie)
        except FeedFetchError:
            raise
        except Exception as exc:
            logger.exception("Unexpected error checking %s/%s %s", feed.platform, feed.username, feed.kind)
            raise FeedFetchError(str(exc) or exc.__class__.__name__, auth=False) from exc

    def _next_check(self, feed: Feed, now: datetime, failures: int) -> str:
        if feed.kind == "avatar":  # rarely changes: the same pace after a failure
            return _iso(next_check_at(now, int(AVATAR_INTERVAL.total_seconds() // 60), 0, self._rand))
        return _iso(next_check_at(now, _interval_minutes(self.settings, feed.platform), failures, self._rand))

    def _save_needs_login(self, feed: Feed, now: datetime) -> None:
        self.store.save_check(
            feed.id,
            now=_iso(now),
            next_check_at=self._next_check(feed, now, 0),
            failures=feed.failures,
            last_error=feed.last_error,
            last_error_auth=feed.last_error_auth,
            needs_login=True,
            error_notified=feed.error_notified,
            baseline_done=feed.baseline_done,
            success=False,
        )

    def _postpone(self, feed: Feed) -> None:
        now = self._clock()
        self.store.save_check(
            feed.id,
            now=_iso(now),
            next_check_at=self._next_check(feed, now, 0),
            failures=feed.failures,
            last_error=feed.last_error,
            last_error_auth=feed.last_error_auth,
            needs_login=feed.needs_login,
            error_notified=feed.error_notified,
            baseline_done=feed.baseline_done,
            success=False,
        )

    def _sibling_alerted(self, feed: Feed) -> bool:
        """Another feed of the same account already sent its (non-cookie) failure alert."""
        return any(
            other.id != feed.id and other.error_notified and not other.last_error_auth
            for other in self.store.feeds_of(feed.profile_id)
        )

    def _other_auth_alerts(self, feed: Feed) -> bool:
        """Another feed of the platform already sent its login (or refusal) alert."""
        for profile in self.store.list_profiles():
            if profile.platform != feed.platform:
                continue
            for other in self.store.feeds_of(profile.id):
                if other.id == feed.id or not other.error_notified or not other.last_error_auth:
                    continue
                # Without a login, an account that never worked is probably private: it says
                # nothing about the ones that did, and must not hide their alert.
                same_cause = (other.last_success_at is None) == (feed.last_success_at is None)
                if feed.platform in COOKIE_PLATFORMS or same_cause:
                    return True
        return False

    async def _failed(self, feed: Feed, profile: Profile, exc: FeedFetchError, now: datetime) -> None:
        if not self.platform_on(feed.platform):
            return  # switched off while this check ran
        failures = feed.failures + 1
        reason = str(exc)
        alert: Notification | None = None
        # TikTok often hides stories from visitors: shown in the list, not worth an alert. Nor is a photo.
        quiet = feed.kind == "avatar" or (feed.platform, feed.kind) == ("tiktok", "stories")
        if not quiet and failures >= FAILURES_BEFORE_ALERT and not feed.error_notified:
            if not exc.auth:
                if not self._sibling_alerted(feed):
                    alert = failing_notification(profile, reason.split(" (Detay:", 1)[0])
            elif not self._other_auth_alerts(feed):
                takes_cookie = feed.platform in COOKIE_PLATFORMS
                alert = auth_notification(feed.platform) if takes_cookie else refused_notification(profile)
        saved = self.store.save_check(
            feed.id,
            now=_iso(now),
            next_check_at=self._next_check(feed, now, failures),
            failures=failures,
            last_error=reason,
            last_error_auth=exc.auth,
            needs_login=False,
            # Marked even when the alert itself fails, so it is not repeated every round.
            error_notified=not quiet and (feed.error_notified or failures >= FAILURES_BEFORE_ALERT),
            baseline_done=feed.baseline_done,
            success=False,
        )
        logger.warning("Watch check failed (%d): %s/%s %s: %s", failures, feed.platform, feed.username, feed.kind, reason)
        if saved is not None and alert is not None:
            await self._send(alert)

    def _changed_avatar(self, feed: Feed, entries: list[FeedEntry], stamp: str) -> Classified:
        """Compared with the last photo only, so going back to an older one is a change as well."""
        last = self.store.last_key(feed.profile_id, "avatar")
        changed = [replace(e, key=f"{e.key}@{stamp}") for e in entries if last is None or not same_avatar(last, e.key)]
        return Classified(new=changed, silent=[]) if feed.baseline_done else Classified(new=[], silent=changed)

    async def _succeeded(self, feed: Feed, profile: Profile, entries: list[FeedEntry], now: datetime) -> None:
        if not self.platform_on(feed.platform):
            return  # switched off while this check ran
        stamp = _iso(now)
        if feed.kind == "avatar":
            result = self._changed_avatar(feed, entries, stamp)
        else:
            result = classify(
                entries,
                self.store.known_keys(profile.id, feed.kind),
                baseline_done=feed.baseline_done,
                added_at=datetime.fromisoformat(feed.profile_added_at),
            )
        self.store.add_items(profile.id, [_new_item(e) for e in result.silent], "silent", stamp)
        self.store.add_items(
            profile.id, [_new_item(e) for e in result.new], "pending" if self.channels else "logged", stamp
        )
        saved = self.store.save_check(
            feed.id,
            now=stamp,
            next_check_at=self._next_check(feed, now, 0),
            failures=0,
            last_error=None,
            last_error_auth=False,
            needs_login=False,
            error_notified=False,
            baseline_done=True,
            success=True,
        )
        if saved is None or not feed.error_notified:
            return
        if not feed.last_error_auth:
            if not self._sibling_alerted(feed):
                await self._send(recovered_notification(profile))
        elif not self._other_auth_alerts(feed):
            takes_cookie = feed.platform in COOKIE_PLATFORMS
            await self._send((auth_recovered_notification if takes_cookie else readable_notification)(feed.platform))

    async def _send(self, notification: Notification) -> bool:
        if not self.channels:
            return False
        results = await asyncio.to_thread(deliver, self.channels, notification)
        return any(error is None for error in results.values())

    async def deliver_pending(self) -> None:
        pending = self.store.pending_items()
        if not pending:
            return
        now = self._clock()
        expired = [i.id for i in pending if datetime.fromisoformat(i.first_seen_at) < now - PENDING_TTL]
        if expired:
            logger.info("Dropping %d watch notification(s) older than 24 hours", len(expired))
            self.store.set_state(expired, "dropped", None)
        live = [i for i in pending if i.id not in set(expired)]
        if not self.channels:
            self.store.set_state([i.id for i in live], "logged", None)
            return

        groups: OrderedDict[tuple[int, str], list] = OrderedDict()
        for item in live:
            groups.setdefault((item.profile_id, item.kind), []).append(item)
        for (profile_id, kind), items in groups.items():
            profile = self.store.get_profile(profile_id)
            if profile is None or not self.platform_on(profile.platform):
                continue
            if len(items) > SUMMARY_THRESHOLD:
                if await self._send(summary_notification(profile, kind, len(items))):
                    self.store.set_state([i.id for i in items], "notified", _iso(self._clock()))
                continue
            for item in items:
                if not self.platform_on(profile.platform):
                    break  # switched off meanwhile; the rest was dropped
                if await self._send(item_notification(profile, item)):
                    self.store.set_state([item.id], "notified", _iso(self._clock()))
