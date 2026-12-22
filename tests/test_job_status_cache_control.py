"""Regression tests for private caching of job status responses."""
from fastapi.testclient import TestClient

import main


def test_job_status_response_is_private_and_not_cached(monkeypatch):
    job_id = "a" * 32
    monkeypatch.setitem(
        main.jobs,
        job_id,
        {
            "status": "working",
            "progress": 42,
            "message": "Procesando video",
            "clips": [],
            "analysis": None,
        },
    )

    response = TestClient(main.app).get(f"/api/jobs/{job_id}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["progress"] == 42
