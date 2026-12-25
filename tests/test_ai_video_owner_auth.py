"""Regression tests for AI-video owner-key authorization."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_video


def test_ai_video_rejects_wrong_owner_key_before_provider_access(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "owner-key-for-test-12345")
    provider_calls = []

    def unexpected_provider_call(*args, **kwargs):
        provider_calls.append((args, kwargs))
        raise AssertionError("Unauthorized requests must not reach Replicate")

    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider_call)

    app = FastAPI()
    ai_video.install_ai_video(app)
    client = TestClient(app)
    wrong_owner = {"x-clipforge-owner-key": "different-owner-key-12345"}

    status = client.get("/api/ai-video/abcdefghij1234", headers=wrong_owner)
    file = client.get("/api/ai-video/abcdefghij1234/file", headers=wrong_owner)

    assert status.status_code == 403
    assert file.status_code == 403
    assert provider_calls == []
