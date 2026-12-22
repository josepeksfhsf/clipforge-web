"""Regression tests for private caching on owner-only AI video responses.

All provider interactions are mocked; no Replicate requests or paid APIs are used.
"""
from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_video


def test_ai_video_status_is_private_and_not_cached(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token-not-used")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "owner-test-key-0123456789")
    monkeypatch.setattr(ai_video, "_prediction", lambda _pid: {"status": "succeeded"})
    app = FastAPI()
    ai_video.install_ai_video(app)

    response = TestClient(app).get(
        "/api/ai-video/abcdefghij",
        headers={"x-clipforge-owner-key": "owner-test-key-0123456789"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "done"}
    assert response.headers["cache-control"] == "private, no-store"


def test_ai_video_file_is_private_and_not_cached(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token-not-used")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "owner-test-key-0123456789")
    monkeypatch.setattr(
        ai_video,
        "_prediction",
        lambda _pid: {
            "status": "succeeded",
            "output": "https://replicate.delivery/video.mp4",
        },
    )
    mp4 = b"0000ftypisom" + b"test-video"
    monkeypatch.setattr(ai_video, "_download", lambda _url: mp4)
    app = FastAPI()
    ai_video.install_ai_video(app)

    response = TestClient(app).get(
        "/api/ai-video/abcdefghij/file",
        headers={"x-clipforge-owner-key": "owner-test-key-0123456789"},
    )

    assert response.status_code == 200
    assert response.content == mp4
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_ai_video_creation_response_is_private_and_not_cached(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token-not-used")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "owner-test-key-0123456789")
    monkeypatch.setattr(ai_video, "_take_slot", lambda: None)
    monkeypatch.setattr(ai_video, "_replicate", lambda *_args: {"id": "abcdefghij"})
    app = FastAPI()
    ai_video.install_ai_video(app)

    response = TestClient(app).post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape at sunset"},
        headers={"x-clipforge-owner-key": "owner-test-key-0123456789"},
    )

    assert response.status_code == 202
    assert response.json() == {"id": "abcdefghij"}
    assert response.headers["cache-control"] == "private, no-store"
