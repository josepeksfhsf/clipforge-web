"""Regression tests for malformed and missing job identifiers on public job routes."""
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


@pytest.mark.parametrize(("method", "path", "expected_status"), [
    ("get", "/api/jobs/{job_id}", 410),
    ("get", "/api/jobs/{job_id}/bundle", 410),
    ("get", "/api/jobs/{job_id}/clips/1", 404),
    ("post", "/api/jobs/{job_id}/copy", 404),
])
def test_canonical_but_unknown_job_id_never_returns_job_data(
    monkeypatch, method, path, expected_status
):
    def unexpected_generation(*args, **kwargs):
        raise AssertionError("social copy generator must not run for an unknown job")

    monkeypatch.setattr(main, "create_social_copy", unexpected_generation)
    job_id = "d" * 32

    with TestClient(main.app) as client:
        url = path.format(job_id=job_id)
        if method == "post":
            response = client.post(
                url,
                json={"number": 1, "platform": "youtube", "style": "intriga", "topic": ""},
            )
        else:
            response = client.get(url)

    assert response.status_code == expected_status
