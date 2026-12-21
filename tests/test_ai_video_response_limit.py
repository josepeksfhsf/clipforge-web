"""Regression: reject oversized provider JSON before parsing it."""
import ai_video
from fastapi import HTTPException


def test_replicate_rejects_response_over_one_mib(monkeypatch):
    class FakeReply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            assert limit == 1024 * 1024 + 1
            return b" " * limit

    class FakeOpener:
        def open(self, request, timeout):
            assert timeout == 30
            return FakeReply()

    monkeypatch.setattr(ai_video, "_token", lambda: "test-token")
    monkeypatch.setattr(ai_video, "_OPENER", FakeOpener())

    try:
        ai_video._replicate("https://api.replicate.com/test")
    except HTTPException as exc:
        assert exc.status_code == 502
    else:
        raise AssertionError("oversized provider response was accepted")
