"""Regression tests for minimizing persisted job metadata.

The local snapshot is recoverable state, not an archive of runtime internals.
"""
import json

import main


def test_persist_job_snapshot_excludes_runtime_and_secret_fields(tmp_path, monkeypatch):
    job_id = "d" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()
    main.jobs[job_id] = {
        "status": "done",
        "progress": 100,
        "message": "ready",
        "created": 123.0,
        "clips": [{"title": "demo"}],
        "analysis": {"score": 90},
        "topic_hint": "demo",
        "output_quality": "1080p",
        "folder": str(folder),
        "copy_cache": {"private": "runtime-only"},
        "owner_key": "must-not-persist",
        "access_token": "must-not-persist",
    }

    main._persist_job(job_id)

    snapshot = json.loads((folder / "status.json").read_text(encoding="utf-8"))
    assert set(snapshot) == set(main.JOB_SNAPSHOT_FIELDS)
    assert snapshot["status"] == "done"
    assert snapshot["clips"] == [{"title": "demo"}]
    assert "folder" not in snapshot
    assert "copy_cache" not in snapshot
    assert "owner_key" not in snapshot
    assert "access_token" not in snapshot
    main.jobs.clear()


def test_restore_job_snapshot_discards_untrusted_extra_fields(tmp_path, monkeypatch):
    import time

    job_id = "e" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    (folder / "short_1.mp4").write_bytes(b"safe clip")
    snapshot = {
        "status": "done",
        "progress": 100,
        "message": "ready",
        "created": time.time(),
        "clips": [{"title": "safe"}],
        "analysis": None,
        "topic_hint": "demo",
        "output_quality": "720",
        "owner_key": "must-not-load",
        "access_token": "must-not-load",
        "arbitrary_runtime_data": "must-not-load",
    }
    (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()

    main._restore_local_jobs()

    restored = main.jobs[job_id]
    assert restored["status"] == "done"
    assert restored["clips"] == [{"title": "safe"}]
    assert restored["folder"] == str(folder)
    assert restored["copy_cache"] == {}
    assert "owner_key" not in restored
    assert "access_token" not in restored
    assert "arbitrary_runtime_data" not in restored
    main.jobs.clear()
