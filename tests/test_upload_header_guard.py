"""Unit-level regressions for upload rejection before parsing or slot reservation."""
import asyncio

import pytest
from starlette.requests import Request

import main


class NeverAcquire:
    def acquire(self, blocking=False):
        pytest.fail("Invalid Content-Length must be rejected before reserving an upload slot")


@pytest.mark.parametrize("content_length", [b"NaN", b"-1", b"9" * 21])
def test_invalid_content_length_never_reserves_slot_or_parses(monkeypatch, content_length):
    monkeypatch.setattr(main, "incoming_slots", NeverAcquire())
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "https",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"content-length", content_length)],
        "server": ("testserver", 443),
        "client": ("127.0.0.1", 12345),
    }
    request = Request(scope)

    async def parser_must_not_run(_request):
        pytest.fail("Invalid Content-Length must be rejected before multipart parsing")

    response = asyncio.run(main.reject_oversized_upload(request, parser_must_not_run))

    assert response.status_code == 411
    assert b"Content-Length" in response.body
