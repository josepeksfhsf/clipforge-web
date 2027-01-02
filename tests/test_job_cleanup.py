"""Regression tests for cleanup of expired jobs during active publishing."""
import os
import time

import pytest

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

def test_cleanup_never_removes_expired_job_folder_outside_root(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    outside = tmp_path / "important-data"
    outside.mkdir()
    protected = outside / "keep.txt"
    protected.write_text("must survive", encoding="utf-8")

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main, "UPLOADS", {})
    job_id = "d" * 32
    main.jobs[job_id] = {
        "status": "done",
        "created": time.time() - main.JOB_TTL_SECONDS - 10,
        "folder": str(outside),
        "clips": [{}],
    }

    main.cleanup_expired_jobs()

    assert job_id not in main.jobs
    assert protected.read_text(encoding="utf-8") == "must survive"

def test_cleanup_never_removes_symlink_target_outside_root(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    outside = tmp_path / "external"
    outside.mkdir()
    protected = outside / "keep.txt"
    protected.write_text("must survive", encoding="utf-8")

    job_id = "e" * 32
    linked_folder = root / job_id
    linked_folder.symlink_to(outside, target_is_directory=True)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main, "UPLOADS", {})
    main.jobs[job_id] = {
        "status": "done",
        "created": time.time() - main.JOB_TTL_SECONDS - 10,
        "folder": str(linked_folder),
        "clips": [{}],
    }

    main.cleanup_expired_jobs()

    assert job_id not in main.jobs
    assert protected.read_text(encoding="utf-8") == "must survive"

def test_cleanup_unlinks_stale_orphan_symlink_without_touching_target(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    outside = tmp_path / "external"
    outside.mkdir()
    protected = outside / "keep.txt"
    protected.write_text("must survive", encoding="utf-8")

    orphan_link = root / ("f" * 32)
    orphan_link.symlink_to(outside, target_is_directory=True)
    old = time.time() - main.JOB_TTL_SECONDS - 10
    os.utime(orphan_link, (old, old), follow_symlinks=False)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main, "UPLOADS", {})

    main.cleanup_expired_jobs()

    assert not orphan_link.is_symlink()
    assert outside.is_dir()
    assert protected.read_text(encoding="utf-8") == "must survive"


def test_cleanup_unlinks_in_root_symlink_without_deleting_another_job(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    target_id = "a" * 32
    target = root / target_id
    target.mkdir()
    protected = target / "keep.mp4"
    protected.write_bytes(b"another active job")

    expired_id = "b" * 32
    redirected = root / expired_id
    redirected.symlink_to(target, target_is_directory=True)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {
        target_id: {
            "status": "working",
            "created": time.time(),
            "folder": str(target),
            "clips": [],
        },
        expired_id: {
            "status": "done",
            "created": time.time() - main.JOB_TTL_SECONDS - 10,
            "folder": str(redirected),
            "clips": [{}],
        },
    })
    monkeypatch.setattr(main, "UPLOADS", {})

    main.cleanup_expired_jobs()

    assert expired_id not in main.jobs
    assert target_id in main.jobs
    assert not redirected.is_symlink()
    assert protected.read_bytes() == b"another active job"


def test_cleanup_discards_corrupt_job_metadata_without_deleting_files(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    folder = root / ("9" * 32)
    folder.mkdir()
    protected = folder / "keep.mp4"
    protected.write_bytes(b"preserve files when metadata is corrupt")

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {
        "9" * 32: {
            "status": "done",
            # Missing "created" reproduces a truncated/corrupt persisted snapshot.
            "folder": str(folder),
            "clips": [],
        }
    })
    monkeypatch.setattr(main, "UPLOADS", {})

    # Cleanup must not raise KeyError or trust a malformed record's path.
    main.cleanup_expired_jobs()

    assert "9" * 32 not in main.jobs
    assert folder.is_dir()
    assert protected.read_bytes() == b"preserve files when metadata is corrupt"


@pytest.mark.parametrize("created", [None, "not-a-timestamp", float("nan"), float("inf"), float("-inf")])
def test_cleanup_discards_invalid_timestamps_without_deleting_files(tmp_path, monkeypatch, created):
    root = tmp_path / "jobs"
    root.mkdir()
    folder = root / ("8" * 32)
    folder.mkdir()
    protected = folder / "keep.mp4"
    protected.write_bytes(b"invalid timestamp must not delete files")

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {
        "8" * 32: {
            "status": "done",
            "created": created,
            "folder": str(folder),
            "clips": [],
        }
    })
    monkeypatch.setattr(main, "UPLOADS", {})

    main.cleanup_expired_jobs()

    assert "8" * 32 not in main.jobs
    assert protected.read_bytes() == b"invalid timestamp must not delete files"


def test_cleanup_discards_non_dict_job_record_without_crashing(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {"7" * 32: ["corrupt", "snapshot"]})
    monkeypatch.setattr(main, "UPLOADS", {})

    main.cleanup_expired_jobs()

    assert "7" * 32 not in main.jobs


def test_cleanup_ignores_corrupt_upload_record_without_crashing(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    root.mkdir()
    folder = root / ("6" * 32)
    folder.mkdir()
    protected = folder / "keep.mp4"
    protected.write_bytes(b"cleanup must still process valid jobs")

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {
        "6" * 32: {
            "status": "done",
            "created": time.time() - main.JOB_TTL_SECONDS - 10,
            "folder": str(folder),
            "clips": [],
        }
    })
    # A malformed upload snapshot must not crash the global cleanup pass.
    monkeypatch.setattr(main, "UPLOADS", {"broken-upload": ["corrupt"]})

    main.cleanup_expired_jobs()

    assert "6" * 32 not in main.jobs
    assert not folder.exists()
