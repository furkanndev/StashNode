"""SQLite job storage and deduplication repository."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Literal

JobStatus = Literal["queued", "downloading", "paused", "completed", "failed"]


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class JobRecord:
    """Representation of a download job stored in SQLite."""

    id: int
    raw_url: str
    canonical_url: str
    platform: str
    status: JobStatus
    file_path: str | None
    file_paths: tuple[str, ...]
    title: str | None
    author: str | None
    error_message: str | None
    created_at: str
    updated_at: str
    completed_at: str | None
    target_folder: str | None = None
    media_format: str = "video"

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> JobRecord:
        raw_paths = row["file_paths_json"]
        if raw_paths:
            try:
                parsed_paths = tuple(str(p) for p in json.loads(raw_paths))
            except json.JSONDecodeError:
                parsed_paths = (row["file_path"],) if row["file_path"] else ()
        elif row["file_path"]:
            parsed_paths = (row["file_path"],)
        else:
            parsed_paths = ()

        keys = row.keys()
        target_folder = row["target_folder"] if "target_folder" in keys else None

        return cls(
            id=int(row["id"]),
            raw_url=str(row["raw_url"]),
            canonical_url=str(row["canonical_url"]),
            platform=str(row["platform"]),
            status=row["status"],
            file_path=row["file_path"],
            file_paths=parsed_paths,
            title=row["title"],
            author=row["author"],
            error_message=row["error_message"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            completed_at=row["completed_at"],
            target_folder=target_folder,
            media_format=row["media_format"] if "media_format" in keys else "video",
        )


class JobRepository:
    """Thread-safe SQLite repository for download jobs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(db_path),
            check_same_thread=False,
            timeout=30.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    raw_url TEXT NOT NULL,
                    canonical_url TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    status TEXT NOT NULL,
                    file_path TEXT,
                    file_paths_json TEXT,
                    title TEXT,
                    author TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    target_folder TEXT
                );
                """
            )
            cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(jobs);").fetchall()
            }
            if "target_folder" not in cols:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN target_folder TEXT;")
            # 1: the server's copy goes once the client says it has the files.
            if "temporary" not in cols:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN temporary INTEGER NOT NULL DEFAULT 0;")
            if "media_format" not in cols:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN media_format TEXT NOT NULL DEFAULT 'video';")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_canonical_status ON jobs(canonical_url, status);"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at DESC, id DESC);"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create_job(
        self,
        *,
        raw_url: str,
        canonical_url: str,
        platform: str,
        target_folder: str | None = None,
        temporary: bool = False,
        media_format: str = "video",
    ) -> JobRecord:
        now = _utc_now_iso()
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO jobs (raw_url, canonical_url, platform, status, created_at, updated_at, target_folder, temporary,
                                  media_format)
                VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)
                """,
                (raw_url, canonical_url, platform, now, now, target_folder, int(temporary), media_format),
            )
            self._conn.commit()
            job_id = int(cursor.lastrowid)
            record = self.get_job(job_id)
            assert record is not None
            return record

    def get_job(self, job_id: int) -> JobRecord | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return JobRecord.from_row(row) if row else None

    def list_jobs(self, *, limit: int = 20, status: str | None = None) -> list[JobRecord]:
        safe_limit = max(1, min(limit, 200))
        with self._lock:
            if status:
                rows = self._conn.execute(
                    "SELECT * FROM jobs WHERE status = ? ORDER BY id DESC LIMIT ?",
                    (status, safe_limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM jobs ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            return [JobRecord.from_row(row) for row in rows]

    def find_reusable_job(
        self,
        canonical_url: str,
        downloads_dir: Path,
        *,
        is_dynamic: bool = False,
        target_folder: str | None = None,
        resolve_path: Callable[[str], Path] | None = None,
        media_format: str = "video",
    ) -> tuple[Literal["already_queued", "already_exists"], JobRecord] | None:
        """Return an active job or (for static media) a completed job whose files exist on disk."""
        folder_key = target_folder or ""
        with self._lock:
            active_row = self._conn.execute(
                """
                SELECT * FROM jobs
                WHERE canonical_url = ?
                  AND COALESCE(target_folder, '') = ?
                  AND media_format = ?
                  AND status IN ('queued', 'downloading', 'paused')
                ORDER BY id DESC
                LIMIT 1
                """,
                (canonical_url, folder_key, media_format),
            ).fetchone()
            if active_row:
                return ("already_queued", JobRecord.from_row(active_row))

            if is_dynamic:
                return None

            completed_row = self._conn.execute(
                """
                SELECT * FROM jobs
                WHERE canonical_url = ?
                  AND COALESCE(target_folder, '') = ?
                  AND media_format = ?
                  AND status = 'completed'
                ORDER BY id DESC
                LIMIT 1
                """,
                (canonical_url, folder_key, media_format),
            ).fetchone()
            if completed_row:
                record = JobRecord.from_row(completed_row)
                locate = resolve_path or downloads_dir.joinpath
                if record.file_paths and all(locate(rel).is_file() for rel in record.file_paths):
                    return ("already_exists", record)

        return None

    def create_or_reuse_job(
        self,
        *,
        raw_url: str,
        canonical_url: str,
        platform: str,
        downloads_dir: Path,
        is_dynamic: bool = False,
        target_folder: str | None = None,
        resolve_path: Callable[[str], Path] | None = None,
        temporary: bool = False,
        media_format: str = "video",
    ) -> tuple[Literal["queued", "already_queued", "already_exists"], JobRecord]:
        """Atomically reuse an active/existing job or enqueue a new job."""
        with self._lock:
            reusable = self.find_reusable_job(
                canonical_url,
                downloads_dir,
                is_dynamic=is_dynamic,
                target_folder=target_folder,
                resolve_path=resolve_path,
                media_format=media_format,
            )
            if reusable is not None:
                # Someone wants to keep what another client only borrowed.
                if not temporary:
                    self._conn.execute("UPDATE jobs SET temporary = 0 WHERE id = ?", (reusable[1].id,))
                    self._conn.commit()
                return reusable
            created = self.create_job(
                raw_url=raw_url,
                canonical_url=canonical_url,
                platform=platform,
                target_folder=target_folder,
                temporary=temporary,
                media_format=media_format,
            )
            return ("queued", created)

    def discard_temporary(self, job_id: int) -> list[str] | None:
        """Forget a finished temporary job and return the files that were only its own.

        None when the job is not a finished temporary one. A file that another job also names
        stays: the server writes over files of the same name.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE id = ? AND temporary = 1 AND status = 'completed'", (job_id,)
            ).fetchone()
            if row is None:
                return None
            others: set[str] = set()
            for other in self._conn.execute("SELECT * FROM jobs WHERE id != ?", (job_id,)):
                others.update(JobRecord.from_row(other).file_paths)
            self._conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            self._conn.commit()
            return [path for path in JobRecord.from_row(row).file_paths if path not in others]

    def mark_downloading(self, job_id: int) -> JobRecord | None:
        now = _utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = 'downloading', error_message = NULL, updated_at = ?
                WHERE id = ?
                """,
                (now, job_id),
            )
            self._conn.commit()
            return self.get_job(job_id)

    def mark_completed(
        self,
        job_id: int,
        *,
        file_paths: list[str],
        title: str | None = None,
        author: str | None = None,
    ) -> JobRecord | None:
        now = _utc_now_iso()
        primary_path = file_paths[0] if file_paths else None
        paths_json = json.dumps(file_paths, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = 'completed',
                    file_path = ?,
                    file_paths_json = ?,
                    title = ?,
                    author = ?,
                    error_message = NULL,
                    updated_at = ?,
                    completed_at = ?
                WHERE id = ?
                """,
                (primary_path, paths_json, title, author, now, now, job_id),
            )
            self._conn.commit()
            return self.get_job(job_id)

    def mark_failed(self, job_id: int, error_message: str) -> JobRecord | None:
        now = _utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = 'failed',
                    error_message = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (error_message[:1000], now, job_id),
            )
            self._conn.commit()
            return self.get_job(job_id)

    def mark_paused(self, job_id: int) -> JobRecord | None:
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET status = 'paused', updated_at = ? WHERE id = ?",
                (_utc_now_iso(), job_id),
            )
            self._conn.commit()
            return self.get_job(job_id)

    def reset_to_queued(self, job_id: int) -> JobRecord | None:
        now = _utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = 'queued',
                    error_message = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, job_id),
            )
            self._conn.commit()
            return self.get_job(job_id)

    def recover_pending_jobs(self) -> list[int]:
        """Reset interrupted 'downloading' jobs back to 'queued' and return FIFO job IDs."""
        now = _utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = 'queued', updated_at = ?
                WHERE status = 'downloading'
                """,
                (now,),
            )
            self._conn.commit()
            rows = self._conn.execute(
                "SELECT id FROM jobs WHERE status = 'queued' ORDER BY id ASC"
            ).fetchall()
            return [int(row["id"]) for row in rows]
