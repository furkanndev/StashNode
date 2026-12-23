"""HTTP routes for profile watch."""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.watch.detect import SUMMARY_THRESHOLD
from app.watch.notify import item_notification, summary_notification
from app.watch.profiles import WATCHED_PLATFORMS, ProfileURLError, display_name, profile_url
from app.watch.service import WatchService
from app.watch.store import DuplicateProfileError, Profile


FEED_LIMIT = 50


class AddProfileRequest(BaseModel):
    url: str


class PlatformRequest(BaseModel):
    enabled: bool


def _service(request: Request) -> WatchService:
    return request.app.state.watch


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hesap bulunamadı.")


def profile_out(watch: WatchService, profile: Profile) -> dict[str, Any]:
    feeds = watch.store.feeds_of(profile.id)
    recent = watch.store.recent_items(profile.id, 1)
    return {
        "id": profile.id,
        "platform": profile.platform,
        "username": profile.username,
        "display_name": display_name(profile.platform, profile.username),
        "profile_url": profile_url(profile.platform, profile.username),
        "paused": profile.paused,
        "added_at": profile.added_at,
        "feeds": [
            {
                "kind": feed.kind,
                "status": watch.feed_status(feed, profile.paused),
                "last_checked_at": feed.last_checked_at,
                "last_success_at": feed.last_success_at,
                "failures": feed.failures,
                "error": feed.last_error.split(" (Detay:", 1)[0] if feed.last_error else None,
            }
            for feed in feeds
        ],
        "last_item": (
            {"kind": recent[0].kind, "url": recent[0].url, "first_seen_at": recent[0].first_seen_at}
            if recent
            else None
        ),
    }


def watch_out(watch: WatchService) -> dict[str, Any]:
    return {
        "enabled": watch.enabled,
        "interval_minutes": watch.settings.watch_interval_minutes,
        "fast_interval_minutes": watch.settings.watch_fast_interval_minutes,
        "channels": watch.channel_names,
        "cookies": watch.cookie_status(),
        "platforms": {platform: watch.platform_on(platform) for platform in WATCHED_PLATFORMS},
        "profiles": [profile_out(watch, p) for p in watch.store.list_profiles()],
    }


def build_router(require_api_key: Callable[..., None]) -> APIRouter:
    router = APIRouter(prefix="/watch", dependencies=[Depends(require_api_key)], tags=["watch"])

    @router.get("")
    async def watch_state(request: Request) -> dict[str, Any]:
        return watch_out(_service(request))

    @router.put("/platforms/{platform}")
    async def switch_platform(request: Request, platform: str, body: PlatformRequest) -> dict[str, Any]:
        """The extension's switches. They hold for everyone using this server, phones included."""
        if platform not in WATCHED_PLATFORMS:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bilinmeyen platform.")
        watch = _service(request)
        request.app.state.settings_store.set_watch_platform(platform, body.enabled)
        watch.set_platform(platform, body.enabled)
        return watch_out(watch)

    @router.get("/notifications")
    async def notifications(request: Request, after: int | None = Query(None, ge=0)) -> dict[str, Any]:
        """New items as ready notifications, for the browser extension. Without `after`, only the cursor."""
        watch = _service(request)
        store = watch.store
        top = store.max_item_id()
        # No cursor yet, or one past the last item (the database was reset): start from now.
        if after is None or after > top:
            return {"last_id": top, "notifications": []}
        items = store.items_after(after, FEED_LIMIT)
        groups: dict[tuple[int, str], list] = {}
        for item in items:
            groups.setdefault((item.profile_id, item.kind), []).append(item)
        out: list[dict[str, Any]] = []
        for (profile_id, kind), group in groups.items():
            profile = store.get_profile(profile_id)
            if profile is None or not watch.platform_on(profile.platform):
                continue
            if len(group) > SUMMARY_THRESHOLD:
                pairs = [(summary_notification(profile, kind, len(group)), group[-1])]
            else:
                pairs = [(item_notification(profile, item), item) for item in group]
            for note, item in pairs:
                out.append({
                    "title": note.title,
                    "body": note.body,
                    "click_url": note.click_url,
                    "image_url": note.image_url,
                    "first_seen_at": item.first_seen_at,
                })
        return {"last_id": items[-1].id if items else after, "notifications": out}

    @router.post("/profiles", status_code=status.HTTP_201_CREATED)
    async def add_profile(request: Request, body: AddProfileRequest) -> dict[str, Any]:
        watch = _service(request)
        try:
            profile = watch.add_profile(body.url)
        except ProfileURLError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except DuplicateProfileError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bu hesap zaten takipte.") from exc
        return profile_out(watch, profile)

    @router.delete("/profiles/{profile_id}")
    async def delete_profile(request: Request, profile_id: int) -> dict[str, bool]:
        if not _service(request).store.delete_profile(profile_id):
            raise _not_found()
        return {"deleted": True}

    @router.get("/profiles/{profile_id}/items")
    async def profile_items(
        request: Request, profile_id: int, limit: int = Query(20, ge=1, le=100)
    ) -> list[dict[str, Any]]:
        watch = _service(request)
        if watch.store.get_profile(profile_id) is None:
            raise _not_found()
        return [
            {
                "kind": item.kind,
                "url": item.url,
                "caption": item.caption,
                "item_date": item.item_date,
                "first_seen_at": item.first_seen_at,
                "state": item.state,
            }
            for item in watch.store.recent_items(profile_id, limit)
        ]

    @router.post("/profiles/{profile_id}/{action}")
    async def control_profile(
        request: Request, profile_id: int, action: Literal["pause", "resume", "check"]
    ) -> dict[str, Any]:
        watch = _service(request)
        profile = watch.store.get_profile(profile_id)
        if profile is None:
            raise _not_found()
        if action == "check":
            if not watch.platform_on(profile.platform):
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Bu platformun takibi kapalı.")
            if not watch.request_check(profile_id):
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Bu hesap en fazla 2 dakikada bir kontrol edilebilir.",
                )
        else:
            profile = watch.store.set_paused(profile_id, action == "pause") or profile
        return profile_out(watch, profile)

    @router.post("/test-notification")
    async def send_test(request: Request) -> dict[str, dict[str, str | None]]:
        return {"results": await run_in_threadpool(_service(request).send_test)}

    return router
