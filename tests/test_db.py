"""Tests for SQLite JobRepository."""

from pathlib import Path

from app.db import JobRepository


def test_job_lifecycle_and_deduplication(tmp_path: Path) -> None:
    downloads_dir = tmp_path / "downloads"
    (downloads_dir / "instagram").mkdir(parents=True)
    repo = JobRepository(tmp_path / "data" / "stashnode.db")

    try:
        canonical = "https://www.instagram.com/p/ABC123/"
        outcome, job = repo.create_or_reuse_job(
            raw_url=canonical,
            canonical_url=canonical,
            platform="instagram",
            downloads_dir=downloads_dir,
        )
        assert outcome == "queued"
        assert job.status == "queued"

        # Queued job should be returned as already_queued.
        reusable = repo.find_reusable_job(canonical, downloads_dir)
        assert reusable is not None
        assert reusable[0] == "already_queued"

        # Multi-slide carousel completed with 2 files on disk.
        rel_1 = "instagram/2026-12-02_user_101.jpg"
        rel_2 = "instagram/2026-12-02_user_102.mp4"
        (downloads_dir / rel_1).write_bytes(b"img")
        (downloads_dir / rel_2).write_bytes(b"mp4")
        completed = repo.mark_completed(
            job.id,
            file_paths=[rel_1, rel_2],
            title="Test Post",
            author="user",
        )
        assert completed is not None
        assert completed.status == "completed"

        reusable_after = repo.find_reusable_job(canonical, downloads_dir)
        assert reusable_after is not None
        assert reusable_after[0] == "already_exists"

        # If one slide was deleted via Samba, all(...) check allows re-downloading cleanly.
        (downloads_dir / rel_1).unlink()
        assert repo.find_reusable_job(canonical, downloads_dir) is None
    finally:
        repo.close()


def test_dynamic_story_dedup_only_while_active(tmp_path: Path) -> None:
    downloads_dir = tmp_path / "downloads"
    (downloads_dir / "instagram" / "stories").mkdir(parents=True)
    repo = JobRepository(tmp_path / "data" / "stashnode.db")

    try:
        story_url = "https://www.instagram.com/stories/ornek/"
        outcome1, job1 = repo.create_or_reuse_job(
            raw_url=story_url,
            canonical_url=story_url,
            platform="instagram",
            downloads_dir=downloads_dir,
            is_dynamic=True,
        )
        assert outcome1 == "queued"

        # Duplicate tap while still queued returns already_queued.
        outcome2, job2 = repo.create_or_reuse_job(
            raw_url=story_url,
            canonical_url=story_url,
            platform="instagram",
            downloads_dir=downloads_dir,
            is_dynamic=True,
        )
        assert outcome2 == "already_queued"
        assert job2.id == job1.id

        # Once completed, sharing the dynamic story URL again allows fetching newer stories.
        rel_story = "instagram/stories/2026-12-02_ornek_555.mp4"
        (downloads_dir / rel_story).write_bytes(b"story")
        repo.mark_completed(job1.id, file_paths=[rel_story], author="ornek")

        outcome3, job3 = repo.create_or_reuse_job(
            raw_url=story_url,
            canonical_url=story_url,
            platform="instagram",
            downloads_dir=downloads_dir,
            is_dynamic=True,
        )
        assert outcome3 == "queued"
        assert job3.id != job1.id
    finally:
        repo.close()


def test_failed_job_not_reused_and_recovery_resets_downloading(tmp_path: Path) -> None:
    downloads_dir = tmp_path / "downloads"
    downloads_dir.mkdir(parents=True)
    repo = JobRepository(tmp_path / "data" / "stashnode.db")

    try:
        job1 = repo.create_job(
            raw_url="https://x.com/u/status/1",
            canonical_url="https://x.com/u/status/1",
            platform="x",
        )
        repo.mark_failed(job1.id, "Network error")
        assert repo.find_reusable_job("https://x.com/u/status/1", downloads_dir) is None

        job2 = repo.create_job(
            raw_url="https://x.com/u/status/2",
            canonical_url="https://x.com/u/status/2",
            platform="x",
        )
        repo.mark_downloading(job2.id)

        job3 = repo.create_job(
            raw_url="https://x.com/u/status/3",
            canonical_url="https://x.com/u/status/3",
            platform="x",
        )

        recovered = repo.recover_pending_jobs()
        assert recovered == [job2.id, job3.id]
        assert repo.get_job(job2.id).status == "queued"
    finally:
        repo.close()
