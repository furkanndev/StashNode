"""Asynchronous sequential queue worker for background media downloads."""

from __future__ import annotations

import asyncio
import logging
import time

from app.config import Settings
from app.db import JobRecord, JobRepository
from app.downloader import JobStopped, MediaDownloadError, VideoDownloader
from app.url_utils import UnsupportedURLError, parse_and_normalize_url

logger = logging.getLogger("stashnode.worker")


class DownloadWorker:
    """Single-consumer async worker that runs yt-dlp jobs sequentially."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: JobRepository,
        downloader: VideoDownloader,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.downloader = downloader
        self._queue: asyncio.Queue[int] = asyncio.Queue()
        self._enqueued_ids: set[int] = set()
        self._waiters: dict[int, asyncio.Event] = {}
        self._task: asyncio.Task[None] | None = None
        self._running: int | None = None
        self._intent: dict[int, str] = {}  # running job -> "pause" | "cancel"
        self._last_finished_at: float = 0.0

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    async def start(self) -> None:
        """Recover pending jobs from SQLite and start the background loop."""
        if self._task is not None and not self._task.done():
            return

        pending_ids = self.repo.recover_pending_jobs()
        for job_id in pending_ids:
            await self.enqueue(job_id)

        if pending_ids:
            logger.info("Recovered %d pending download job(s) from database.", len(pending_ids))

        self._task = asyncio.create_task(self._run_loop(), name="stashnode-worker")

    async def stop(self) -> None:
        """Stop the worker task gracefully."""
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def enqueue(self, job_id: int) -> None:
        """Add a job ID to the download queue if not already queued."""
        if job_id in self._enqueued_ids:
            return
        self._enqueued_ids.add(job_id)
        self._waiters.setdefault(job_id, asyncio.Event())
        await self._queue.put(job_id)

    async def control(self, job_id: int, action: str) -> JobRecord | None:
        """Pause, resume or cancel a job that has not finished."""
        job = self.repo.get_job(job_id)
        if job is None or job.status in {"completed", "failed"}:
            return job

        if job_id == self._running:
            # The download thread owns the job: it is only asked here, and the status is
            # written when it returns.
            if action == "resume":
                self._intent.pop(job_id, None)
                self._call_downloader("allow", job_id)
            else:
                self._intent[job_id] = action
                self._call_downloader("request_stop", job_id)
        elif action == "pause":
            return self.repo.mark_paused(job_id)
        elif action == "cancel":
            self._call_downloader("discard", job_id)
            return self.repo.mark_failed(job_id, "İptal edildi.")
        elif job.status == "paused":
            self.repo.reset_to_queued(job_id)
            await self.enqueue(job_id)
        return self.repo.get_job(job_id)

    def _call_downloader(self, method: str, job_id: int) -> None:
        action = getattr(self.downloader, method, None)
        if action is not None:
            action(job_id)

    async def wait_for_job(self, job_id: int, timeout: float = 60.0) -> JobRecord | None:
        """Optionally wait until a job reaches a terminal state or timeout expires."""
        record = self.repo.get_job(job_id)
        if record is None or record.status in {"completed", "failed", "paused"}:
            return record

        event = self._waiters.setdefault(job_id, asyncio.Event())
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass
        return self.repo.get_job(job_id)

    async def _apply_cooldown_if_needed(self) -> None:
        delay = self.settings.download_delay_seconds
        if delay <= 0 or self._last_finished_at <= 0:
            return
        elapsed = time.monotonic() - self._last_finished_at
        remaining = delay - elapsed
        if remaining > 0:
            logger.debug("Applying %.2fs rate-limit cooldown before next download.", remaining)
            await asyncio.sleep(remaining)

    async def _run_loop(self) -> None:
        while True:
            job_id = await self._queue.get()
            waiter = self._waiters.setdefault(job_id, asyncio.Event())
            again = False
            try:
                await self._apply_cooldown_if_needed()

                # Read after the pause above: it may have been paused or cancelled meanwhile.
                job = self.repo.get_job(job_id)
                if job is None or job.status != "queued":
                    continue

                self._running = job_id
                self.repo.mark_downloading(job_id)
                logger.info("Downloading job %s [%s]: %s", job_id, job.platform, job.canonical_url)

                try:
                    media_kind = parse_and_normalize_url(job.canonical_url).media_kind
                except UnsupportedURLError:
                    media_kind = "post"

                result = await asyncio.to_thread(
                    self.downloader.download,
                    job.canonical_url,
                    job.platform,
                    job_id,
                    media_kind,
                    job.target_folder,
                    **({} if job.media_format == "video" else {"media_format": job.media_format}),
                )
                self.repo.mark_completed(
                    job_id,
                    file_paths=result.relative_paths,
                    title=result.title,
                    author=result.author,
                )
                logger.info("Job %s completed: %s", job_id, ", ".join(result.relative_paths))
            except asyncio.CancelledError:
                raise
            except JobStopped:
                intent = self._intent.get(job_id)
                if intent == "pause":
                    self.repo.mark_paused(job_id)
                elif intent == "cancel":
                    self._call_downloader("discard", job_id)
                    self.repo.mark_failed(job_id, "İptal edildi.")
                else:  # resumed before the thread had stopped
                    self.repo.reset_to_queued(job_id)
                    again = True
                logger.info("Job %s stopped (%s)", job_id, intent or "resume")
            except MediaDownloadError as exc:
                logger.warning("Job %s failed: %s", job_id, exc)
                self.repo.mark_failed(job_id, str(exc))
            except Exception as exc:
                logger.exception("Job %s encountered unexpected error", job_id)
                self.repo.mark_failed(job_id, f"Beklenmeyen sunucu hatası: {exc}")
            finally:
                self._last_finished_at = time.monotonic()
                self._enqueued_ids.discard(job_id)
                waiter.set()
                self._waiters.pop(job_id, None)
                self._queue.task_done()
                self._running = None
                self._intent.pop(job_id, None)
                self._call_downloader("allow", job_id)
                if again:
                    await self.enqueue(job_id)
