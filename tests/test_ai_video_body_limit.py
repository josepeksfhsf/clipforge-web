"""Regression tests for pre-parse AI video request size limits."""
from fastapi.testclient import TestClient
import main


def test_ai_video_rejects_oversized_body_before_json_parsing():
    # Invalid JSON on purpose: a 413 proves the middleware rejects it before FastAPI parsing.
    body = b"{" + b"x" * (16 * 1024)
    with TestClient(main.app) as client:
        response = client.post(
            "/api/ai-video",
            content=body,
            headers={"content-type": "application/json"},
        )
    assert response.status_code == 413
    assert "16 KiB" in response.json()["detail"]


def test_ai_video_small_body_reaches_endpoint_validation():
    # The test environment has no Replicate credentials; 503 proves the body
    # passed the size middleware and reached the endpoint's configuration check.
    with TestClient(main.app) as client:
        response = client.post(
            "/api/ai-video",
            json={"prompt": "A short cinematic scene"},
        )
    assert response.status_code == 503
    assert "no está configurado" in response.json()["detail"]
