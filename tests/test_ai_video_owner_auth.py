"""Security regressions for owner-only AI video endpoints.

These tests use a fresh FastAPI app and never contact Replicate.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_video


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token-not-used")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "owner-test-key-0123456789")
    app = FastAPI()
    ai_video.install_ai_video(app)

    def unexpected_provider_call(*args, **kwargs):
        raise AssertionError("unauthorized requests must not contact Replicate")

    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider_call)
    return TestClient(app)


def send(client, method, path, payload=None, headers=None):
    headers = headers or {}
    if method == "post":
        return client.post(path, json=payload, headers=headers)
    return client.get(path, headers=headers)


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("post", "/api/ai-video", {"prompt": "A cinematic vertical scene"}),
        ("get", "/api/ai-video/abcdefghij", None),
        ("get", "/api/ai-video/abcdefghij/file", None),
    ],
)
@pytest.mark.parametrize("owner_key", [None, "wrong-owner-key-0123456789"])
def test_ai_video_routes_reject_missing_or_wrong_owner_key(
    client, owner_key, method, path, payload
):
    headers = {} if owner_key is None else {"x-clipforge-owner-key": owner_key}
    response = send(client, method, path, payload, headers)
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("post", "/api/ai-video", {"prompt": "A cinematic vertical scene"}),
        ("get", "/api/ai-video/abcdefghij", None),
        ("get", "/api/ai-video/abcdefghij/file", None),
    ],
)
def test_ai_video_routes_fail_closed_when_provider_or_owner_is_unconfigured(
    client, monkeypatch, method, path, payload
):
    monkeypatch.delenv("CLIPFORGE_OWNER_KEY")
    response = send(client, method, path, payload)
    assert response.status_code == 503
