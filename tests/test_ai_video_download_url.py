"""Regression tests for the AI-video download URL allowlist."""

import pytest
from fastapi import HTTPException

import ai_video


@pytest.mark.parametrize(
    "url",
    [
        "http://replicate.delivery/video.mp4",
        "https://replicate.delivery.evil.example/video.mp4",
        "https://replicate.delivery@attacker.example/video.mp4",
        "https://replicate.delivery:443/video.mp4",
    ],
)
def test_ai_video_download_rejects_untrusted_url_before_network(monkeypatch, url):
    def unexpected_open(*args, **kwargs):
        raise AssertionError("Untrusted download URLs must be rejected before network access")

    monkeypatch.setattr(ai_video, "_OPENER", type("NoNetwork", (), {"open": unexpected_open})())

    with pytest.raises(HTTPException) as exc:
        ai_video._download(url)

    assert exc.value.status_code == 502
