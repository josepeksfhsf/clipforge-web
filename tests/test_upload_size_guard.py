"""Regression tests for the pre-parse upload size gate."""
from fastapi.testclient import TestClient

import main


def test_job_upload_rejects_invalid_content_length_before_form_parse(monkeypatch):
    def unexpected_parse(*args, **kwargs):
        raise AssertionError("multipart parsing must not run for invalid Content-Length")

    monkeypatch.setattr(main, "normalize_video_url", unexpected_parse)
    with TestClient(main.app) as client:
        response = client.post(
            "/api/jobs",
            content=b"",
            headers={"content-length": "chunked"},
        )

    assert response.status_code == 411
    assert "Content-Length" in response.json()["detail"]


def test_job_upload_rejects_oversized_content_length_before_form_parse(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 1024)

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("multipart parsing must not run for oversized uploads")

    monkeypatch.setattr(main, "normalize_video_url", unexpected_parse)
    oversized = main.MAX_BYTES + 1024 * 1024 + 1
    with TestClient(main.app) as client:
        response = client.post(
            "/api/jobs",
            content=b"",
            headers={"content-length": str(oversized)},
        )

    assert response.status_code == 413
    assert "500 MB" in response.json()["detail"]
