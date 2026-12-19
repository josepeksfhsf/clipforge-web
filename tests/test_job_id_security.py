"""Regression tests for malformed job identifiers on public job routes."""
import pytest
from fastapi.testclient import TestClient

import main


@pytest.mark.parametrize("job_id", [
    "a" * 31,  # too short
    "a" * 33,  # too long
    "A" * 32,  # uppercase is not canonical
    "g" * 32,  # non-hexadecimal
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


@pytest.mark.parametrize("job_id", [
    "a" * 31,
    "a" * 33,
    "A" * 32,
    "g" * 32,
])
def test_social_copy_rejects_invalid_job_id_without_calling_generator(monkeypatch, job_id):
    def unexpected_generation(*args, **kwargs):
        raise AssertionError("social copy generator must not run for an invalid/missing job")

    monkeypatch.setattr(main, "create_social_copy", unexpected_generation)
    with TestClient(main.app) as client:
        response = client.post(
            f"/api/jobs/{job_id}/copy",
            json={"number": 1, "platform": "youtube", "style": "intriga", "topic": ""},
        )

    assert response.status_code == 404
