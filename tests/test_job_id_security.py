"""Regression tests for malformed job identifiers on public job routes.

These tests use only an in-process FastAPI client; no media, network, or paid API
is involved. They ensure malformed identifiers cannot reach job/file lookup code.
"""
import pytest
from fastapi.testclient import TestClient

import main


@pytest.mark.parametrize("job_id", [
    "a" * 31,          # too short
    "a" * 33,          # too long
    "A" * 32,          # uppercase is outside the canonical format
    "g" * 32,          # non-hexadecimal
])
@pytest.mark.parametrize("path", [
    "/api/jobs/{job_id}",
    "/api/jobs/{job_id}/bundle",
    "/api/jobs/{job_id}/clips/1",
])
def test_job_routes_reject_noncanonical_ids_before_lookup(job_id, path):
    with TestClient(main.app) as client:
        response = client.get(path.format(job_id=job_id))

    assert response.status_code == 404
