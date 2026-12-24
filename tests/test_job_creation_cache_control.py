"""Regression tests for private job creation responses."""
import main


def test_job_creation_response_is_never_cached(client, monkeypatch):
    # Do not render or contact any provider; only exercise the HTTP route.
    monkeypatch.setattr(main, "render", lambda *args: None)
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
