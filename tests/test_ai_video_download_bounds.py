"""Offline regression tests for bounded Replicate media downloads."""

import threading

import pytest
from fastapi import HTTPException

import ai_video


class FakeReply:
    def __init__(self, payload):
        self.payload = payload
        self.read_limit = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        self.read_limit = limit
        return self.payload


class FakeOpener:
    def __init__(self, reply):
        self.reply = reply

    def open(self, request, timeout):
        assert request.full_url == "https://replicate.delivery/output.mp4"
        return self.reply


@pytest.mark.parametrize(
    "payload",
    [
        b"x" * 17,                 # one byte over the configured limit
        b"bad!xxxx1234",            # 12 bytes, but no MP4 ftyp signature
    ],
)
def test_rejected_download_is_bounded_and_releases_slot(monkeypatch, payload):
    monkeypatch.setattr(ai_video, "MAX_VIDEO_BYTES", 16)
    slot = threading.BoundedSemaphore(1)
    monkeypatch.setattr(ai_video, "_DOWNLOAD_SLOT", slot)
    reply = FakeReply(payload)
    monkeypatch.setattr(ai_video, "_OPENER", FakeOpener(reply))

    with pytest.raises(HTTPException) as error:
        ai_video._download("https://replicate.delivery/output.mp4")

    assert error.value.status_code == 502
    assert reply.read_limit == 17  # maximum + one byte, never an unbounded read

    # Rejected responses must not leak the single concurrent-download slot.
    assert slot.acquire(blocking=False)
    slot.release()
