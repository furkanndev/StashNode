"""FastAPI entrypoint and HTTP API for StashNode."""

from __future__ import annotations

import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import gallery_dl
import yt_dlp.version
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app.config import Settings, load_settings
from app.db import JobRecord, JobRepository, JobStatus
from app.downloader import VideoDownloader, get_cookie_status
from app.settings_api import build_settings_router
from app.settings_store import SettingsAuth, SettingsStore, effective_settings
from app.url_utils import (
    UnsupportedURLError,
    normalize_target_folder,
    parse_and_normalize_url,
    title_filename,
)
from app.version import BUILD, VERSION
from app.youtube_formats import KINDS, parse_format, subtitle_language
from app.watch.api import build_router as build_watch_router
from app.watch.fetch import Fetcher, make_fetcher
from app.watch.notify import build_channels
from app.watch.service import WatchService
from app.watch.store import WatchStore
from app.worker import DownloadWorker


class DownloadRequest(BaseModel):
    """Request body sent by iOS Shortcuts or HTTP clients."""

    url: str = Field(..., min_length=1, description="Instagram, X, TikTok, Facebook veya YouTube bağlantısı")
    folder: str | None = Field(
        default=None,
        description="İsteğe bağlı hedef alt klasör (ör. medias/tiktok/edits)",
    )
    temporary: bool = Field(
        default=False,
        description="Sunucu kopyası, istemci dosyayı aldığını bildirince silinir (tarayıcı eklentisi)",
    )
    format: str | None = Field(
        default=None,
        description="Yalnızca YouTube: video (varsayılan), mp3, mp3:128, mp3:192, mp3:320, subtitles:<dil>, thumbnail",
    )


class DownloadResponse(BaseModel):
    """Response returned by POST /download."""

    status: str
    job_id: int
    platform: str
    canonical_url: str
    target_folder: str | None = None
    file_path: str | None = None
    file_paths: list[str] = Field(default_factory=list)
    message: str
    error_message: str | None = None
    format: str = "video"


class JobResponse(BaseModel):
    """Detailed representation of a download job."""

    id: int
    raw_url: str
    canonical_url: str
    platform: str
    target_folder: str | None = None
    status: JobStatus
    file_path: str | None
    file_paths: list[str]
    title: str | None
    author: str | None
    error_message: str | None
    created_at: str
    updated_at: str
    completed_at: str | None
    progress: int | None = None
    format: str = "video"

    @classmethod
    def from_record(cls, record: JobRecord) -> JobResponse:
        return cls(
            id=record.id,
            raw_url=record.raw_url,
            canonical_url=record.canonical_url,
            platform=record.platform,
            target_folder=record.target_folder,
            status=record.status,
            file_path=record.file_path,
            file_paths=list(record.file_paths),
            title=record.title,
            author=record.author,
            error_message=record.error_message,
            created_at=record.created_at,
            updated_at=record.updated_at,
            completed_at=record.completed_at,
            format=record.media_format,
        )


logger = logging.getLogger("stashnode.api")


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def _require_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> None:
    settings: Settings = request.app.state.settings
    expected = settings.api_key
    if not expected:
        return

    provided = (x_api_key or "").strip() or (_extract_bearer_token(authorization) or "")
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Geçersiz veya eksik API anahtarı.",
        )


def _short_error_summary(error_message: str | None) -> str:
    if not error_message:
        return "İndirme başarısız oldu."
    short = error_message.split(" (Detay:", 1)[0].strip()
    return f"İndirilemedi: {short}" if short else "İndirme başarısız oldu."


def _completed_summary(job: JobRecord, *, prefix: str) -> str:
    if not job.file_paths:
        return f"{prefix}."
    first_name = Path(job.file_paths[0]).name
    if len(job.file_paths) > 1:
        return f"{prefix} ({len(job.file_paths)} dosya): {first_name}"
    return f"{prefix}: {first_name}"


def _response_from_job(job: JobRecord, *, response_status: str, message: str) -> DownloadResponse:
    return DownloadResponse(
        status=response_status,
        job_id=job.id,
        platform=job.platform,
        canonical_url=job.canonical_url,
        target_folder=job.target_folder,
        file_path=job.file_path,
        file_paths=list(job.file_paths),
        message=message,
        error_message=job.error_message,
        format=job.media_format,
    )


_ICON_PATH = Path(__file__).resolve().parent / "assets" / "icon.png"

_GUIDE_DIR = _ICON_PATH.parent / "guide"

_HOME_PATH = Path(__file__).resolve().parent / "web" / "index.html"


def create_app(
    settings: Settings | None = None,
    downloader: VideoDownloader | None = None,
    watch_fetcher: Fetcher | None = None,
    watch_channels: list | None = None,
) -> FastAPI:
    """Create and configure a FastAPI application instance."""
    active_settings = settings or load_settings()
    _configure_logging(active_settings.log_level)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        active_settings.ensure_directories()
        repo = JobRepository(active_settings.db_path)
        active_downloader = downloader or VideoDownloader(active_settings)
        worker = DownloadWorker(
            settings=active_settings,
            repo=repo,
            downloader=active_downloader,
        )
        application.state.settings = active_settings
        application.state.repo = repo
        application.state.worker = worker
        application.state.downloader = active_downloader

        # What was entered on the settings page wins over the environment.
        settings_store = SettingsStore(active_settings.db_path)
        application.state.settings_store = settings_store
        application.state.settings_auth = SettingsAuth(settings_store)
        watch_settings = effective_settings(active_settings, settings_store)

        watch_store = WatchStore(active_settings.db_path)
        watch = WatchService(
            watch_settings,
            watch_store,
            watch_fetcher or make_fetcher(active_settings.gallery_dl_cache_path),
            build_channels(watch_settings) if watch_channels is None else watch_channels,
            off=settings_store.watch_off(),
        )
        application.state.watch = watch

        await worker.start()
        await watch.start()
        try:
            yield
        finally:
            await watch.stop()
            await worker.stop()
            watch_store.close()
            settings_store.close()
            repo.close()

    application = FastAPI(
        title="StashNode",
        description="Self-hosted Instagram, X, TikTok, Facebook & YouTube media downloader for iOS Shortcuts + Samba.",
        version=VERSION,
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    application.state.settings = active_settings

    @application.get("/", include_in_schema=False)
    async def root() -> HTMLResponse:
        page = _HOME_PATH.read_text(encoding="utf-8")
        return HTMLResponse(content=page.replace("{{VERSION}}", VERSION).replace("{{BUILD}}", BUILD))

    @application.get("/docs", include_in_schema=False)
    async def custom_swagger_ui() -> HTMLResponse:
        return get_swagger_ui_html(
            openapi_url=application.openapi_url or "/openapi.json",
            title="StashNode — API",
            swagger_favicon_url="/icon.png",
        )

    @application.get("/icon.png", include_in_schema=False)
    @application.get("/favicon.ico", include_in_schema=False)
    @application.get("/apple-touch-icon.png", include_in_schema=False)
    async def app_icon() -> FileResponse:
        if not _ICON_PATH.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Icon not found")
        return FileResponse(_ICON_PATH, media_type="image/png")

    @application.get("/guide/{name}", include_in_schema=False)
    async def guide_image(name: str) -> FileResponse:
        path = _GUIDE_DIR / name
        if path.suffix != ".png" or not path.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
        return FileResponse(path, media_type="image/png")

    @application.get("/health", tags=["system"])
    async def health(request: Request) -> dict[str, object]:
        worker: DownloadWorker = request.app.state.worker
        cfg: Settings = request.app.state.settings
        watch: WatchService = request.app.state.watch
        return {
            "app": "StashNode",
            "status": "ok",
            "version": VERSION,
            "build": BUILD,
            "yt_dlp_version": yt_dlp.version.__version__,
            "gallery_dl_version": gallery_dl.__version__,
            "queue_size": worker.queue_size,
            "auth_enabled": cfg.api_key is not None,
            "youtube_formats": list(KINDS),
            "cookies": get_cookie_status(cfg.cookies_dir),
            "watch": {
                "enabled": watch.enabled,
                "profiles": len(watch.store.list_profiles()),
                "channels": watch.channel_names,
            },
        }

    @application.post(
        "/download",
        response_model=DownloadResponse,
        dependencies=[Depends(_require_api_key)],
        tags=["downloads"],
    )
    async def submit_download(
        request: Request,
        payload: DownloadRequest,
        wait: bool = Query(default=False, description="İndirme bitene kadar bekle"),
        timeout: float = Query(default=60.0, ge=1.0, le=300.0),
    ) -> JSONResponse:
        cfg: Settings = request.app.state.settings
        repo: JobRepository = request.app.state.repo
        worker: DownloadWorker = request.app.state.worker

        try:
            parsed = parse_and_normalize_url(payload.url)
            target_folder = normalize_target_folder(payload.folder)
        except UnsupportedURLError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        try:
            media_format = parse_format(payload.format)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        if media_format != "video" and parsed.platform != "youtube":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="MP3, altyazı ve kapak fotoğrafı yalnızca YouTube bağlantılarında var.",
            )

        outcome, job = repo.create_or_reuse_job(
            raw_url=parsed.raw_url,
            canonical_url=parsed.canonical_url,
            platform=parsed.platform,
            downloads_dir=cfg.downloads_dir,
            resolve_path=cfg.resolve_download_path,
            is_dynamic=parsed.is_dynamic,
            target_folder=target_folder,
            temporary=payload.temporary,
            media_format=media_format,
        )

        if outcome == "already_exists":
            body = _response_from_job(
                job,
                response_status="already_exists",
                message=_completed_summary(job, prefix="Zaten kayıtlı"),
            )
            return JSONResponse(status_code=status.HTTP_200_OK, content=body.model_dump())

        if job.status == "paused":
            job = await worker.control(job.id, "resume") or job

        if outcome == "already_queued":
            if wait:
                updated = await worker.wait_for_job(job.id, timeout=timeout) or job
                if updated.status == "completed":
                    msg = _completed_summary(updated, prefix="İndirildi")
                elif updated.status == "failed":
                    msg = _short_error_summary(updated.error_message)
                else:
                    msg = "İndirme hâlâ devam ediyor."
                body = _response_from_job(updated, response_status=updated.status, message=msg)
                return JSONResponse(status_code=status.HTTP_200_OK, content=body.model_dump())

            body = _response_from_job(
                job,
                response_status="already_queued",
                message="Bu paylaşım zaten indirme kuyruğunda.",
            )
            return JSONResponse(status_code=status.HTTP_200_OK, content=body.model_dump())

        await worker.enqueue(job.id)

        if wait:
            finished = await worker.wait_for_job(job.id, timeout=timeout) or job
            if finished.status == "completed":
                msg = _completed_summary(finished, prefix="İndirildi")
            elif finished.status == "failed":
                msg = _short_error_summary(finished.error_message)
            else:
                msg = "İndirme arka planda devam ediyor."
            body = _response_from_job(finished, response_status=finished.status, message=msg)
            return JSONResponse(status_code=status.HTTP_200_OK, content=body.model_dump())

        body = _response_from_job(
            job,
            response_status="queued",
            message="İndirme kuyruğuna alındı.",
        )
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=body.model_dump())

    @application.get(
        "/folders",
        response_model=list[str],
        dependencies=[Depends(_require_api_key)],
        tags=["downloads"],
    )
    async def list_folders(request: Request) -> list[str]:
        """List existing download subdirectories (useful for iOS Shortcuts folder pickers)."""
        cfg: Settings = request.app.state.settings
        extra = cfg.extra_disk_roots()
        found: set[tuple[str, ...]] = {(name,) for name in extra}
        for prefix, root in [((), cfg.downloads_dir), *(((n,), p) for n, p in extra.items())]:
            # Bagli diskler buyuk olabilir: listelenmeyecek derinlige hic inme.
            for current, dirs, _files in os.walk(root):
                parts = (*prefix, *Path(current).relative_to(root).parts)
                if not parts:
                    # Disk ayri baglaniyorsa ana klasordeki ayni adli eski dizin gosterilmez.
                    dirs[:] = [name for name in dirs if name not in extra]
                found.update((*parts, name) for name in dirs)
                if len(parts) >= 3:
                    dirs.clear()
        return ["/".join(parts) for parts in sorted(found)]

    @application.get(
        "/jobs",
        response_model=list[JobResponse],
        dependencies=[Depends(_require_api_key)],
        tags=["jobs"],
    )
    async def list_jobs(
        request: Request,
        limit: int = Query(default=20, ge=1, le=200),
        job_status: JobStatus | None = Query(default=None, alias="status"),
    ) -> list[JobResponse]:
        repo: JobRepository = request.app.state.repo
        return [JobResponse.from_record(job) for job in repo.list_jobs(limit=limit, status=job_status)]

    @application.get(
        "/jobs/{job_id}",
        response_model=JobResponse,
        dependencies=[Depends(_require_api_key)],
        tags=["jobs"],
    )
    async def get_job(request: Request, job_id: int) -> JobResponse:
        repo: JobRepository = request.app.state.repo
        job = repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="İş kaydı bulunamadı.")
        response = JobResponse.from_record(job)
        if job.status in {"downloading", "paused"}:
            response.progress = getattr(request.app.state.downloader, "progress", {}).get(job_id)
        return response

    @application.get(
        "/jobs/{job_id}/files/{index}",
        response_class=FileResponse,
        dependencies=[Depends(_require_api_key)],
        tags=["jobs"],
    )
    async def get_job_file(request: Request, job_id: int, index: int) -> FileResponse:
        """Send one downloaded file back to the client (used by the browser extension)."""
        cfg: Settings = request.app.state.settings
        repo: JobRepository = request.app.state.repo
        job = repo.get_job(job_id)
        if job is not None and job.status == "completed" and 0 <= index < len(job.file_paths):
            path = cfg.resolve_download_path(job.file_paths[index])
            if path.is_file():
                # A browser may ignore the name the extension asks for and use this one.
                language = subtitle_language(job.media_format)
                extension = f".{language}{path.suffix}" if language else path.suffix
                named = title_filename(job.title, extension) if job.platform == "youtube" else None
                return FileResponse(path, filename=named or path.name)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dosya bulunamadı.")

    @application.post(
        "/jobs/{job_id}/retry",
        response_model=DownloadResponse,
        dependencies=[Depends(_require_api_key)],
        tags=["jobs"],
    )
    async def retry_job(request: Request, job_id: int) -> JSONResponse:
        repo: JobRepository = request.app.state.repo
        worker: DownloadWorker = request.app.state.worker

        job = repo.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="İş kaydı bulunamadı.")

        if job.status in {"queued", "downloading"}:
            body = _response_from_job(
                job,
                response_status="already_queued",
                message="Bu iş zaten kuyrukta veya indiriliyor.",
            )
            return JSONResponse(status_code=status.HTTP_200_OK, content=body.model_dump())

        reset_job = repo.reset_to_queued(job_id)
        assert reset_job is not None
        await worker.enqueue(job_id)
        body = _response_from_job(
            reset_job,
            response_status="queued",
            message="İş yeniden kuyruğa alındı.",
        )
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=body.model_dump())

    # Must come before the {action} route, which would otherwise swallow "discard".
    @application.post(
        "/jobs/{job_id}/discard",
        dependencies=[Depends(_require_api_key)],
        tags=["jobs"],
    )
    async def discard_job(request: Request, job_id: int) -> dict[str, bool]:
        """Delete a temporary download once the client has it. Other jobs are left alone."""
        cfg: Settings = request.app.state.settings
        repo: JobRepository = request.app.state.repo
        if repo.get_job(job_id) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="İş bulunamadı.")
        paths = repo.discard_temporary(job_id)
        for relative in paths or []:
            try:
                cfg.resolve_download_path(relative).unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Geçici dosya silinemedi: %s (%s)", relative, exc)
        return {"deleted": paths is not None}

    @application.post(
        "/jobs/{job_id}/{action}",
        response_model=JobResponse,
        dependencies=[Depends(_require_api_key)],
        tags=["jobs"],
    )
    async def control_job(
        request: Request, job_id: int, action: Literal["pause", "resume", "cancel"]
    ) -> JobResponse:
        worker: DownloadWorker = request.app.state.worker
        job = await worker.control(job_id, action)
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="İş kaydı bulunamadı.")
        return JobResponse.from_record(job)

    application.include_router(build_watch_router(_require_api_key))
    application.include_router(build_settings_router(_require_api_key))

    return application


app = create_app()
