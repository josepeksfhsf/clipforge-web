"""Regression tests for private job creation responses."""
from fastapi.testclient import TestClient

import main


def test_job_creation_response_is_never_cached(monkeypatch, tmp_path):
    # Keep the test isolated: do not render video or contact an external provider.
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "render", lambda *args: None)
    main.jobs.clear()
    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/jobs",
                data={
                    "rights": "true",
                    "url": "https://www.youtube.com/watch?v=abcdefghijk",
                    "length": "30",
                    "count": "1",
                },
            )
        assert response.status_code == 202, response.text
        assert response.headers["cache-control"] == "private, no-store, max-age=0"
        assert response.headers["pragma"] == "no-cache"
        assert response.json()["id"] in main.jobs
    finally:
        main.jobs.clear()
