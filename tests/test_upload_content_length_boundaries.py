"""Boundary regressions for the upload Content-Length guard."""
import asyncio

import pytest
from fastapi import Request
from starlette.responses import Response

import main


def _request(length):
    headers = [] if length is None else [(b"content-length", str(length).encode("ascii"))]
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/api/jobs",
            "raw_path": b"/api/jobs",
            "query_string": b"",
            "headers": headers,
            "server": ("test", 80),
            "client": ("test", 1234),
        }
    )


def test_upload_rejects_declared_size_above_limit_before_acquiring_slot(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 100)
    acquired = False

    class Slot:
        def acquire(self, blocking=False):
            nonlocal acquired
            acquired = True
            return True

        def release(self):
            raise AssertionError("slot must not be acquired for oversized requests")

    monkeypatch.setattr(main, "incoming_slots", Slot())

    async def call_next(_request):
        raise AssertionError("oversized request must not reach multipart parsing")

    response = asyncio.run(
        main.reject_oversized_upload(_request(100 + 1024 * 1024 + 1), call_next)
    )

    assert response.status_code == 413
    assert acquired is False


@pytest.mark.parametrize("length", [0, 100 + 1024 * 1024])
def test_upload_allows_declared_size_at_or_below_limit_and_releases_slot(
    monkeypatch, length
):
    monkeypatch.setattr(main, "MAX_BYTES", 100)

    class Slot:
        acquired = 0
        released = 0

        def acquire(self, blocking=False):
            self.acquired += 1
            return True

        def release(self):
            self.released += 1

    slot = Slot()
    monkeypatch.setattr(main, "incoming_slots", slot)

    async def call_next(_request):
        return Response("accepted", status_code=202)

    response = asyncio.run(main.reject_oversized_upload(_request(length), call_next))

    assert response.status_code == 202
    assert slot.acquired == 1
    assert slot.released == 1



def test_upload_releases_slot_when_downstream_processing_raises(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 100)

    class Slot:
        acquired = 0
        released = 0

        def acquire(self, blocking=False):
            self.acquired += 1
            return True

        def release(self):
            self.released += 1

    slot = Slot()
    monkeypatch.setattr(main, "incoming_slots", slot)

    async def call_next(_request):
        raise RuntimeError("multipart processing failed")

    with pytest.raises(RuntimeError, match="multipart processing failed"):
        asyncio.run(main.reject_oversized_upload(_request(50), call_next))

    assert slot.acquired == 1
    assert slot.released == 1
