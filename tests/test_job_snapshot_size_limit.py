"""Reject oversized local job snapshots before JSON decoding."""
import json
import time

import main


def test_restore_skips_snapshot_larger_than_configured_limit(monkeypatch, tmp_path):
    job_id = "d" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    snapshot = {
        "status": "error",
        "progress": 0,
        "message": "oversized snapshot",
        "created": time.time(),
        "clips": [],
        "analysis": None,
        "topic_hint": "safe",
        "output_quality": "720",
        "padding": "x" * (main.MAX_JOB_SNAPSHOT_BYTES + 1),
    }
    (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "jobs", {})

    main._restore_local_jobs()

    assert job_id not in main.jobs


def test_restore_accepts_snapshot_at_configured_size_limit(monkeypatch, tmp_path):
    job_id = "e" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    snapshot = {
        "status": "error",
        "progress": 0,
        "message": "valid boundary",
        "created": time.time(),
        "clips": [],
        "analysis": None,
        "topic_hint": "safe",
        "output_quality": "720",
    }
    serialized = json.dumps(snapshot, ensure_ascii=False)
    padding_size = main.MAX_JOB_SNAPSHOT_BYTES - len(serialized.encode("utf-8"))
    assert padding_size >= 0
    snapshot["padding"] = "x" * padding_size
    serialized = json.dumps(snapshot, ensure_ascii=False)
    # JSON encoding adds a small fixed amount for the padding key/value.
    if len(serialized.encode("utf-8")) > main.MAX_JOB_SNAPSHOT_BYTES:
        snapshot["padding"] = snapshot["padding"][:-(len(serialized.encode("utf-8")) - main.MAX_JOB_SNAPSHOT_BYTES)]
        serialized = json.dumps(snapshot, ensure_ascii=False)
    (folder / "status.json").write_text(serialized, encoding="utf-8")
    assert (folder / "status.json").stat().st_size == main.MAX_JOB_SNAPSHOT_BYTES
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "jobs", {})

    main._restore_local_jobs()

    assert job_id in main.jobs
