"""Regression tests for cleanup of expired jobs during active publishing."""
import os
import time

import main


def test_cleanup_preserves_expired_job_while_youtube_publish_is_active(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "jobs", {})
    job_id = "a" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    (folder / "short_1.mp4").write_bytes(b"active publish source")
    main.jobs[job_id] = {
        "status": "done",
        "created": time.time() - main.JOB_TTL_SECONDS - 10,
        "folder": str(folder),
        "clips": [{}],
    }
    monkeypatch.setattr(
        main,
        "UPLOADS",
        {"upload-1": {"job_id": job_id, "status": "working"}},
    )

    main.cleanup_expired_jobs()

    assert job_id in main.jobs
    assert folder.is_dir()
    assert (folder / "short_1.mp4").is_file()


def test_cleanup_removes_expired_completed_job_and_stale_orphan_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main, "UPLOADS", {})

    job_id = "b" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    main.jobs[job_id] = {
        "status": "done",
        "created": time.time() - main.JOB_TTL_SECONDS - 10,
        "folder": str(folder),
        "clips": [{}],
    }

    orphan = tmp_path / ("c" * 32)
    orphan.mkdir()
    old = time.time() - main.JOB_TTL_SECONDS - 10
    os.utime(orphan, (old, old))

    main.cleanup_expired_jobs()

    assert job_id not in main.jobs
    assert not folder.exists()
    assert not orphan.exists()
