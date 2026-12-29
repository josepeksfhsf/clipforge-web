"""Regression tests for the public job-status response contract."""
from fastapi.testclient import TestClient

import main


def test_job_status_does_not_expose_internal_job_metadata(monkeypatch):
    job_id = "d" * 32
    public_values = {
        "status": "done",
        "progress": 100,
        "message": "ready",
        "clips": [{"number": 1}],
        "analysis": None,
    }
    monkeypatch.setitem(
        main.jobs,
        job_id,
        {
            **public_values,
            "folder": "/private/worker/path",
            "created": 1767000000,
            "copy_cache": {"private": "cached data"},
            "owner_id": "internal-owner-id",
            "internal_secret": "must-not-be-returned",
        },
    )

    with TestClient(main.app) as client:
        response = client.get(f"/api/jobs/{job_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload == public_values
    assert "folder" not in payload
    assert "owner_id" not in payload
    assert "internal_secret" not in payload
