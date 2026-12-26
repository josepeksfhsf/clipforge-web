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
        "https://cdn.replicate.delivery/video.mp4",
        "https://replicate.delivery./video.mp4",
        "https://replicate%2edelivery/video.mp4",
        "https://replicate。delivery/video.mp4",
    ],
)
def test_ai_video_download_rejects_untrusted_url_before_network(monkeypatch, url):
    def unexpected_open(*args, **kwargs):
        raise AssertionError("Untrusted download URLs must be rejected before network access")

    monkeypatch.setattr(ai_video, "_OPENER", type("NoNetwork", (), {"open": unexpected_open})())

    with pytest.raises(HTTPException) as exc:
        ai_video._download(url)

    assert exc.value.status_code == 502


def test_ai_video_download_accepts_exact_cdn_host_without_forwarding_api_token(monkeypatch):
    # A valid minimal MP4 file signature: bytes 4-7 must be the literal ftyp marker.
    expected = b"\x00\x00\x00\x0cftypmp42"

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return expected

    class NoNetwork:
        def open(self, request, timeout):
            assert request.full_url == "https://replicate.delivery/video.mp4"
            assert request.get_header("Authorization") is None
            return Reply()

    monkeypatch.setenv("REPLICATE_API_TOKEN", "must-not-be-forwarded")
    monkeypatch.setattr(ai_video, "_OPENER", NoNetwork())

    assert ai_video._download("https://replicate.delivery/video.mp4") == expected
