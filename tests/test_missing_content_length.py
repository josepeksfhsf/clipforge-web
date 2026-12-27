"""Regression tests for uploads without an explicit Content-Length.

Chunked uploads are intentionally rejected before multipart parsing in this beta.
The early 411 response must also remain private and must not reserve capacity.
"""
import asyncio

import pytest
from starlette.requests import Request

import main


def make_request(headers):
    return Request({
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    })


@pytest.mark.parametrize("headers", [
    [],
    [(b"transfer-encoding", b"chunked")],
])
def test_missing_content_length_is_rejected_before_parser_and_slot(headers, monkeypatch):
    class Slot:
        acquired = 0

        def acquire(self, blocking=False):
            self.acquired += 1
            return True

        def release(self):
            pytest.fail("A rejected request must not release an unacquired slot")

    slot = Slot()
    monkeypatch.setattr(main, "incoming_slots", slot)
    request = make_request(headers)

    async def parser(_request):
        pytest.fail("Multipart parsing must not run without Content-Length")

    response = asyncio.run(main.reject_oversized_upload(request, parser))

    assert response.status_code == 411
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["Pragma"] == "no-cache"
    assert slot.acquired == 0
