"""Regression coverage for symlink-safe local job recovery."""
import json
import time

import main


def test_restore_ignores_symlinked_job_directory_and_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    # Keep this test independent: never clear the process-wide jobs registry.
    monkeypatch.setattr(main, "jobs", {})
    outside = tmp_path / "outside"
    outside.mkdir()
    payload = outside / "status.json"
    payload.write_text(json.dumps({
        "status": "done", "progress": 100, "message": "ready",
        "created": time.time(), "clips": [{}], "analysis": None
    }), encoding="utf-8")

    linked_snapshot = tmp_path / ("d" * 32)
    linked_snapshot.mkdir()
    (linked_snapshot / "status.json").symlink_to(payload)
    linked_folder = tmp_path / ("e" * 32)
    linked_folder.symlink_to(outside, target_is_directory=True)

    main._restore_local_jobs()

    assert "d" * 32 not in main.jobs
    assert "e" * 32 not in main.jobs
