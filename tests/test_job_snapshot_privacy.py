"""Regression tests: persisted job snapshots must contain only public status fields."""
import json

import main


def test_persisted_job_snapshot_excludes_paths_and_private_caches(monkeypatch, tmp_path):
    job_id = "a" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    private_path = "/private/uploads/customer-video.mp4"
    private_copy = "social-copy-secret-marker"
    job = {
        "status": "done",
        "progress": 100,
        "message": "¡Clips listos!",
        "created": 1_798_000_000.0,
        "clips": [{"name": "Short 1"}],
        "analysis": None,
        "topic_hint": "demo",
        "output_quality": "720",
        "folder": private_path,
        "copy_cache": {"token": private_copy},
        "owner_key": "owner-secret-marker",
        "provider_token": "provider-secret-marker",
    }
    monkeypatch.setattr(main, "jobs", {job_id: job})

    main._persist_job(job_id)

    snapshot_path = folder / "status.json"
    # _persist_job writes under the job's folder, so point the job to this fixture.
    job["folder"] = str(folder)
    main._persist_job(job_id)
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))

    assert set(snapshot) == set(main.JOB_SNAPSHOT_FIELDS)
    serialized = snapshot_path.read_text(encoding="utf-8")
    assert private_path not in serialized
    assert private_copy not in serialized
    assert "owner-secret-marker" not in serialized
    assert "provider-secret-marker" not in serialized
