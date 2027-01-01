"""Regression tests for private data exclusion from local job snapshots."""
import json

import main


def test_persisted_job_snapshot_excludes_owner_and_internal_fields(tmp_path, monkeypatch):
    """Disk snapshots must not persist ownership secrets or internal filesystem/cache data."""
    job_id = "a" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    job = {
        "folder": str(folder),
        "status": "done",
        "progress": 100,
        "message": "ready",
        "created": 1_798_800_000,
        "clips": [],
        "analysis": {},
        "topic_hint": "gaming",
        "output_quality": "720",
        # Internal fields must never cross the snapshot serialization boundary.
        "owner_id": "user-private-123",
        "copy_cache": {"private": "generated copy"},
        "session_token": "do-not-persist",
        "internal_path": "/srv/private/source.mp4",
    }
    monkeypatch.setattr(main, "jobs", {job_id: job})

    main._persist_job(job_id)

    snapshot_path = folder / "status.json"
    assert snapshot_path.is_file()
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))

    assert set(snapshot) == set(main.JOB_SNAPSHOT_FIELDS)
    assert snapshot["status"] == "done"
    assert snapshot["progress"] == 100
    for private_key in ("owner_id", "copy_cache", "session_token", "internal_path", "folder"):
        assert private_key not in snapshot
    serialized = snapshot_path.read_text(encoding="utf-8")
    assert "user-private-123" not in serialized
    assert "do-not-persist" not in serialized
    assert "/srv/private/source.mp4" not in serialized
