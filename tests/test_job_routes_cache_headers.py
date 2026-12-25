"""Regression tests for private cache headers across all job API routes."""
import pytest
from fastapi.testclient import TestClient

import main


@pytest.mark.parametrize(
    ("method", "path", "payload", "expected_status"),
    [
        ("GET", "/api/jobs/" + "a" * 32 + "/clips/1", None, 404),
        ("GET", "/api/jobs/" + "b" * 32 + "/bundle", None, 410),
        ("POST", "/api/jobs/" + "c" * 32 + "/copy", {"number": 1}, 404),
    ],
)
def test_job_media_and_copy_errors_are_never_cached(
    monkeypatch, method, path, payload, expected_status
):
    monkeypatch.setattr(main, "jobs", {})

    with TestClient(main.app) as client:
        response = client.request(method, path, json=payload)

    assert response.status_code == expected_status
    assert response.headers["cache-control"] == "private, no-store"
