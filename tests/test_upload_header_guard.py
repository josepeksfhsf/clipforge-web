"""Unit-level regressions for upload rejection before parsing or slot reservation."""
import asyncio

import pytest
from starlette.requests import Request

import main


class NeverAcquire:
    def acquire(self, blocking=False):
        pytest.fail("Invalid Content-Length must be rejected before reserving an upload slot")


class AlwaysBusy:
    def acquire(self, blocking=False):
        return False


def make_request(content_length):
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
    return Request(scope)


@pytest.mark.parametrize("content_length", [b"NaN", b"-1", b"9" * 21])
def test_invalid_content_length_never_reserves_slot_or_parses(monkeypatch, content_length):
    monkeypatch.setattr(main, "incoming_slots", NeverAcquire())
    request = make_request(content_length)

    async def parser_must_not_run(_request):
        pytest.fail("Invalid Content-Length must be rejected before multipart parsing")

    response = asyncio.run(main.reject_oversized_upload(request, parser_must_not_run))

    assert response.status_code == 411
    assert b"Content-Length" in response.body


def test_oversized_content_length_never_reserves_slot_or_parses(monkeypatch):
    monkeypatch.setattr(main, "incoming_slots", NeverAcquire())
    content_length = str(main.MAX_BYTES + 1024 * 1024 + 1).encode("ascii")
    request = make_request(content_length)

    async def parser_must_not_run(_request):
        pytest.fail("Oversized Content-Length must be rejected before multipart parsing")

    response = asyncio.run(main.reject_oversized_upload(request, parser_must_not_run))

    assert response.status_code == 413
    assert b"500 MB" in response.body


def test_busy_upload_slot_returns_private_no_store_without_parsing(monkeypatch):
    monkeypatch.setattr(main, "incoming_slots", AlwaysBusy())
    request = make_request(b"1")

    async def parser_must_not_run(_request):
        pytest.fail("A busy upload slot must reject before multipart parsing")

    response = asyncio.run(main.reject_oversized_upload(request, parser_must_not_run))

    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["Pragma"] == "no-cache"
    assert b"Servidor ocupado" in response.body
