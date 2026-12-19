"""Focused security/concurrency regressions for the optional Replicate integration.

These tests never contact Replicate and never require API credentials or paid balance.
"""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

import ai_video


def test_ai_video_quota_is_atomic_under_concurrency(monkeypatch):
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "5")
    monkeypatch.setattr(ai_video, "_CALLS", [])
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: 10_000.0)

    def reserve():
        try:
            ai_video._take_slot()
            return "reserved"
        except HTTPException as exc:
            assert exc.status_code == 429
            return "rejected"

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _: reserve(), range(40)))

    assert results.count("reserved") == 5
    assert results.count("rejected") == 35
    assert len(ai_video._CALLS) == 5


@pytest.mark.parametrize("prediction_id", [
    "", "../etc/passwd", "abcdefghij?expand=1", "A" * 20, "short",
])
def test_prediction_rejects_malformed_ids_without_provider_call(monkeypatch, prediction_id):
    def unexpected(*args, **kwargs):
        pytest.fail("Malformed prediction ID must not reach the provider")

    monkeypatch.setattr(ai_video, "_replicate", unexpected)
    with pytest.raises(HTTPException) as exc:
        ai_video._prediction(prediction_id)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("url", [
    "http://replicate.delivery/video.mp4",
    "https://replicate.delivery.evil.example/video.mp4",
    "https://evilreplicate.delivery/video.mp4",
    "https://user@replicate.delivery/video.mp4",
    "https://replicate.delivery:443/video.mp4",
    "https://127.0.0.1/video.mp4",
])
def test_download_rejects_untrusted_destinations_before_network(monkeypatch, url):
    class NeverOpen:
        def open(self, *args, **kwargs):
            pytest.fail("Untrusted download URL must be rejected before network access")

    monkeypatch.setattr(ai_video, "_OPENER", NeverOpen())
    with pytest.raises(HTTPException) as exc:
        ai_video._download(url)
    assert exc.value.status_code == 502



def test_download_never_forwards_replicate_api_token_to_media_cdn(monkeypatch):
    class FakeReply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return b"\x00\x00\x00\x00ftypisom"

    class InspectingOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://replicate.delivery/video.mp4"
            assert request.get_header("Authorization") is None
            return FakeReply()

    monkeypatch.setattr(ai_video, "_token", lambda: "secret-replicate-token")
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())

    result = ai_video._download("https://replicate.delivery/video.mp4")

    assert result[4:8] == b"ftyp"


def test_owner_guard_rejects_missing_or_wrong_key_without_provider_access(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("REPLICATE_API_TOKEN", "configured-token")
    # 32 UTF-8 bytes: the configured integration must reach the 403 key comparison.
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "correct-owner-secret-32-bytes!!!")

    for supplied in ("", "wrong-owner-secret", "correct-owner-secret-32-byte"):
        request = SimpleNamespace(headers={"x-clipforge-owner-key": supplied})
        with pytest.raises(HTTPException) as exc:
            ai_video._require_owner(request)
        assert exc.value.status_code == 403


def test_owner_guard_fails_closed_when_video_integration_is_unconfigured(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("REPLICATE_API_TOKEN", "")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "correct-owner-secret-32-bytes!!!")
    request = SimpleNamespace(headers={"x-clipforge-owner-key": "correct-owner-secret-32-bytes!!!"})

    with pytest.raises(HTTPException) as exc:
        ai_video._require_owner(request)
    assert exc.value.status_code == 503


def test_owner_key_requires_at_least_32_utf8_bytes(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "configured-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "a" * 31)
    assert not ai_video.ai_video_available()

    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "a" * 32)
    assert ai_video.ai_video_available()


def test_ai_video_quota_expires_after_rolling_24_hours(monkeypatch):
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "1")
    monkeypatch.setattr(ai_video, "_CALLS", [])
    clock = [100_000.0]
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: clock[0])

    first = ai_video._take_slot()
    assert first == 100_000.0
    with pytest.raises(HTTPException) as exc:
        ai_video._take_slot()
    assert exc.value.status_code == 429

    # The rolling 24-hour window expires the old reservation.
    clock[0] += 86_400.0
    second = ai_video._take_slot()
    assert second == clock[0]
    assert ai_video._CALLS == [second]

def test_owner_key_minimum_is_measured_in_utf8_bytes(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "configured-token")

    # Sixteen two-byte characters meet the 32-byte minimum.
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "é" * 16)
    assert ai_video.ai_video_available()

    # Fifteen two-byte characters plus one ASCII character are only 31 bytes.
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "é" * 15 + "a")
    assert not ai_video.ai_video_available()
