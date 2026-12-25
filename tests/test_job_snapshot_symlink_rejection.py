"""Reject symlinked paths during local job recovery."""
import json
import time

import main


def _snapshot():
    return {
        "status": "error",
        "progress": 0,
        "message": "safe fixture",
        "created": time.time(),
        "clips": [],
        "analysis": None,
        "topic_hint": "safe",
        "output_quality": "720",
    }


def test_restore_skips_job_directory_symlink_outside_root(monkeypatch, tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    job_id = "a" * 32
    (outside / "status.json").write_text(json.dumps(_snapshot()), encoding="utf-8")
    (root / job_id).symlink_to(outside, target_is_directory=True)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})

    main._restore_local_jobs()

    assert job_id not in main.jobs


def test_restore_skips_status_file_symlink_outside_job_directory(monkeypatch, tmp_path):
    root = tmp_path / "root"
    folder = root / ("b" * 32)
    outside = tmp_path / "outside.json"
    folder.mkdir(parents=True)
    outside.write_text(json.dumps(_snapshot()), encoding="utf-8")
    (folder / "status.json").symlink_to(outside)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})

    main._restore_local_jobs()

    assert folder.name not in main.jobs
