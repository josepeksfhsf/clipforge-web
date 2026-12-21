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
