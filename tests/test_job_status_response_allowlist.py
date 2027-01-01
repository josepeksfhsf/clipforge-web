"""Regression: job status must expose only the documented public fields."""
from fastapi.testclient import TestClient

import main


def test_job_status_does_not_expose_internal_job_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    job_id = "d" * 32
    internal_folder = str(tmp_path / "private-job-dir")
    main.jobs[job_id] = {
        "status": "done",
        "progress": 100,
        "message": "Clips listos",
        "clips": [{"number": 1}],
        "analysis": {"summary": "ok"},
        "created": 123,
        "folder": internal_folder,
        "copy_cache": {"private": "cached-provider-output"},
        "owner_id": "internal-owner-42",
        "provider_token": "must-never-be-returned",
    }
    try:
        response = TestClient(main.app).get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        payload = response.json()
        assert set(payload) == {"status", "progress", "message", "clips", "analysis"}
        serialized = response.text
        assert internal_folder not in serialized
        assert "cached-provider-output" not in serialized
        assert "internal-owner-42" not in serialized
        assert "must-never-be-returned" not in serialized
    finally:
        main.jobs.pop(job_id, None)
