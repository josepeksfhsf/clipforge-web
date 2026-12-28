"""Regression tests for bounded, symlink-safe local job recovery."""
import json
import time

import pytest

import main


@pytest.fixture
def restore_root(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()
    yield tmp_path
    main.jobs.clear()


def snapshot():
    return {"status": "queued", "progress": 0, "message": "queued",
            "created": time.time(), "clips": []}


def test_restore_skips_oversized_status_snapshot(restore_root):
    job_id = "a" * 32
    folder = restore_root / job_id
    folder.mkdir()
    payload = json.dumps(snapshot()).encode() + b" " * main.MAX_JOB_SNAPSHOT_BYTES
    (folder / "status.json").write_bytes(payload)

    main._restore_local_jobs()

    assert job_id not in main.jobs


def test_restore_skips_symlinked_status_file(restore_root, tmp_path):
    job_id = "b" * 32
    folder = restore_root / job_id
    folder.mkdir()
    outside = tmp_path / "outside-status.json"
    outside.write_text(json.dumps(snapshot()), encoding="utf-8")
    try:
        (folder / "status.json").symlink_to(outside)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"symlinks unavailable: {exc}")

    main._restore_local_jobs()

    assert job_id not in main.jobs


def test_restore_skips_symlinked_job_directory(restore_root, tmp_path):
    job_id = "c" * 32
    outside = tmp_path / "outside-job"
    outside.mkdir()
    (outside / "status.json").write_text(json.dumps(snapshot()), encoding="utf-8")
    try:
        (restore_root / job_id).symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError) as exc:
        pytest.skip(f"directory symlinks unavailable: {exc}")

    main._restore_local_jobs()

    assert job_id not in main.jobs


@pytest.mark.parametrize("payload", [
    [],
    {"status": "queued", "created": float("nan"), "clips": []},
    {"status": "done", "created": time.time(), "clips": {}},
])
def test_restore_skips_malformed_snapshot_schema(restore_root, payload):
    job_id = "d" * 32
    folder = restore_root / job_id
    folder.mkdir()
    (folder / "status.json").write_text(json.dumps(payload), encoding="utf-8")

    main._restore_local_jobs()

    assert job_id not in main.jobs
