"""HTTP regressions for private, non-cacheable job API responses."""
from fastapi.testclient import TestClient

import main


def assert_private_no_store(response):
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"


def test_invalid_job_id_error_is_not_cached():
    with TestClient(main.app) as client:
        response = client.get("/api/jobs/not-a-valid-id")

    assert response.status_code == 404
    assert_private_no_store(response)


def test_missing_job_error_is_not_cached():
    job_id = "d" * 32
    main.jobs.pop(job_id, None)
    try:
        with TestClient(main.app) as client:
            response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 410
        assert_private_no_store(response)
    finally:
        main.jobs.pop(job_id, None)
