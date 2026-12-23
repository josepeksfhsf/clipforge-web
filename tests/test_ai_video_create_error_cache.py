"""Regression tests for private cache headers on AI video creation errors.

All provider calls are forbidden in these tests; no network or API credits are used.
"""
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import ai_video


OWNER_KEY = "owner-key-0123456789-abcdef012345"


def _client(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token-not-used")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", OWNER_KEY)
    app = FastAPI()
    ai_video.install_ai_video(app)
    return TestClient(app)


def _assert_private_error(response, status_code):
    assert response.status_code == status_code
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_ai_video_creation_wrong_owner_error_is_private(monkeypatch):
    calls = []

    def unexpected(*_args, **_kwargs):
        calls.append(True)
        raise AssertionError("unauthorized creation must not consume quota or call provider")

    monkeypatch.setattr(ai_video, "_take_slot", unexpected)
    monkeypatch.setattr(ai_video, "_replicate", unexpected)
    response = _client(monkeypatch).post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape"},
        headers={"x-clipforge-owner-key": "wrong-owner-key"},
    )

    _assert_private_error(response, 403)
    assert calls == []


def test_ai_video_creation_unconfigured_owner_error_is_private(monkeypatch):
    calls = []

    def unexpected(*_args, **_kwargs):
        calls.append(True)
        raise AssertionError("unconfigured creation must not consume quota or call provider")

    monkeypatch.setattr(ai_video, "_take_slot", unexpected)
    monkeypatch.setattr(ai_video, "_replicate", unexpected)
    client = _client(monkeypatch)
    monkeypatch.delenv("CLIPFORGE_OWNER_KEY", raising=False)
    response = client.post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape"},
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    _assert_private_error(response, 503)
    assert calls == []


def test_ai_video_creation_quota_error_is_private(monkeypatch):
    def exhausted():
        raise HTTPException(429, "quota exhausted")

    monkeypatch.setattr(ai_video, "_take_slot", exhausted)
    monkeypatch.setattr(
        ai_video,
        "_replicate",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("quota rejection must happen before provider lookup")
        ),
    )
    response = _client(monkeypatch).post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape"},
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    _assert_private_error(response, 429)


def test_ai_video_creation_invalid_prompt_error_is_private(monkeypatch):
    monkeypatch.setattr(
        ai_video,
        "_take_slot",
        lambda: (_ for _ in ()).throw(
            AssertionError("invalid prompt must be rejected before quota reservation")
        ),
    )
    monkeypatch.setattr(
        ai_video,
        "_replicate",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("invalid prompt must not call provider")
        ),
    )
    response = _client(monkeypatch).post(
        "/api/ai-video",
        json={"prompt": "x"},
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    _assert_private_error(response, 400)


def test_ai_video_creation_provider_rejection_is_private(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_video, "_take_slot", lambda: None)

    def rejected(*_args, **_kwargs):
        calls.append(True)
        return {}

    monkeypatch.setattr(ai_video, "_replicate", rejected)
    response = _client(monkeypatch).post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape"},
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    _assert_private_error(response, 502)
    assert calls == [True]



def test_ai_video_creation_framework_validation_error_is_private(monkeypatch):
    def unexpected(*_args, **_kwargs):
        raise AssertionError("invalid request must not reserve quota or call provider")

    monkeypatch.setattr(ai_video, "_take_slot", unexpected)
    monkeypatch.setattr(ai_video, "_replicate", unexpected)
    response = _client(monkeypatch).post(
        "/api/ai-video",
        json=[],
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    _assert_private_error(response, 422)
