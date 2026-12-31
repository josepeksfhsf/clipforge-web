"""Regression test: job status responses must not be cached."""
from fastapi.testclient import TestClient

import main


def test_job_status_is_private_and_never_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    job_id = "a" * 32
    main.jobs[job_id] = {
        "status": "done",
        "progress": 100,
        "message": "¡Clips listos!",
        "clips": [],
        "analysis": None,
        "created": 1,
        "folder": str(tmp_path),
    }
    try:
        response = TestClient(main.app).get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "done"
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["pragma"] == "no-cache"
    finally:
        main.jobs.pop(job_id, None)
