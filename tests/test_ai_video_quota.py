"""Regression tests for the process-local AI video rolling quota."""
import pytest
from fastapi import HTTPException

import ai_video


def test_ai_video_quota_rejects_calls_after_configured_limit(monkeypatch):
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "2")
    monkeypatch.setattr(ai_video, "_CALLS", [])
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: 100.0)

    ai_video._take_slot()
    ai_video._take_slot()

    with pytest.raises(HTTPException) as error:
        ai_video._take_slot()

    assert error.value.status_code == 429
    assert ai_video._CALLS == [100.0, 100.0]


def test_ai_video_quota_expires_calls_at_rolling_24_hour_boundary(monkeypatch):
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "1")
    monkeypatch.setattr(ai_video, "_CALLS", [0.0])
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: 86400.0)

    # A call exactly 24 hours old is outside the rolling quota window.
    ai_video._take_slot()

    assert ai_video._CALLS == [86400.0]


def test_ai_video_quota_clamps_negative_limit_to_zero(monkeypatch):
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "-1")
    monkeypatch.setattr(ai_video, "_CALLS", [])
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: 200.0)

    with pytest.raises(HTTPException) as error:
        ai_video._take_slot()

    assert error.value.status_code == 429
    assert ai_video._CALLS == []
