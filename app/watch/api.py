"""HTTP routes for profile watch."""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.watch.profiles import ProfileURLError, profile_url
from app.watch.service import WatchService
from app.watch.store import DuplicateProfileError, Profile


class AddProfileRequest(BaseModel):
    url: str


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


def build_router(require_api_key: Callable[..., None]) -> APIRouter:
    router = APIRouter(prefix="/watch", dependencies=[Depends(require_api_key)], tags=["watch"])

    @router.get("")
    async def watch_state(request: Request) -> dict[str, Any]:
        watch = _service(request)
        return {
            "enabled": watch.enabled,
            "interval_minutes": watch.settings.watch_interval_minutes,
            "channels": watch.channel_names,
            "cookies": watch.cookie_status(),
            "profiles": [profile_out(watch, p) for p in watch.store.list_profiles()],
        }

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
