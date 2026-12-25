"""Restored job snapshots must discard fields outside the public allowlist."""
import json
import time

import main


def test_restore_local_jobs_discards_untrusted_private_fields(monkeypatch, tmp_path):
    job_id = "b" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    snapshot = {
        "status": "error",
        "progress": 0,
        "message": "Interrupted job",
        "created": time.time(),
        "clips": [],
        "analysis": None,
        "topic_hint": "safe topic",
        "output_quality": "720",
        "source_path": "/private/customer/upload.mp4",
        "copy_cache": {"secret": "social-copy-secret"},
        "owner_key": "owner-secret-marker",
        "provider_token": "provider-secret-marker",
    }
    (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "jobs", {})

    main._restore_local_jobs()

    restored = main.jobs[job_id]
    assert set(restored) == set(main.JOB_SNAPSHOT_FIELDS) | {"folder", "copy_cache"}
    assert restored["copy_cache"] == {}
    for private_field in ("source_path", "owner_key", "provider_token"):
        assert private_field not in restored
    assert restored["message"] == "Interrupted job"
