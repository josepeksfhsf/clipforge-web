"""Regression tests for private cache headers on job status responses."""
from fastapi.testclient import TestClient

import main


def test_job_status_is_never_cached(monkeypatch):
    job_id = "a" * 32
    monkeypatch.setattr(
        main,
        "jobs",
        {
            job_id: {
                "status": "working",
                "progress": 42,
                "message": "Procesando",
                "clips": [],
                "analysis": None,
            }
        },
    )

    with TestClient(main.app) as client:
        response = client.get(f"/api/jobs/{job_id}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["progress"] == 42
