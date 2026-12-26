"""Regression tests for ambiguous upload framing headers.

These tests exercise the ASGI middleware directly so the HTTP client/proxy layer
cannot normalize duplicate headers before ClipForge sees them.
"""
import asyncio

import pytest
from starlette.requests import Request
from starlette.responses import Response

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
    [(b"content-length", b"10"), (b"content-length", b"10")],
    [(b"content-length", b"10"), (b"content-length", b"11")],
    [(b"Content-Length", b"10"), (b"cOnTeNt-LeNgTh", b"11")],
])
def test_duplicate_content_length_variants_are_rejected_before_parser(headers):
    request = make_request(headers)
    called = False

    async def parser(_request):
        nonlocal called
        called = True
        pytest.fail("The multipart/parser stage must not run for duplicate lengths")

    response = asyncio.run(main.reject_oversized_upload(request, parser))

    assert response.status_code == 400
    assert b"duplicado" in response.body
    assert called is False


@pytest.mark.parametrize("headers", [
    [],
    [(b"content-length", b"+10")],
    [(b"content-length", b" 10")],
    [(b"content-length", b"10 ")],
    [(b"content-length", b"999999999999999999999")],
    [(b"content-length", b"\xff")],
    [(b"content-length", b"1\xff0")],
    [(b"content-length", b"10\xff")],
    [(b"content-length", b"\xff10")],
    [(b"content-length", b"10, 10")],
])
def test_missing_or_malformed_content_length_rejected_before_parser(headers, monkeypatch):
    class NeverAcquire:
        def acquire(self, blocking=False):
            pytest.fail("Invalid framing must be rejected before reserving an upload slot")

    monkeypatch.setattr(main, "incoming_slots", NeverAcquire())
    request = make_request(headers)

    async def parser(_request):
        pytest.fail("Invalid framing must be rejected before multipart parsing")

    response = asyncio.run(main.reject_oversized_upload(request, parser))

    assert response.status_code == 411


@pytest.mark.parametrize("transfer_encoding", [b"chunked", b"gzip, chunked"])
def test_content_length_with_transfer_encoding_is_rejected_before_parser(transfer_encoding, monkeypatch):
    class NeverAcquire:
        def acquire(self, blocking=False):
            pytest.fail("Conflicting HTTP framing must be rejected before reserving an upload slot")

    monkeypatch.setattr(main, "incoming_slots", NeverAcquire())
    request = make_request([
        (b"content-length", b"10"),
        (b"transfer-encoding", transfer_encoding),
    ])

    async def parser(_request):
        pytest.fail("Conflicting HTTP framing must be rejected before multipart parsing")

    response = asyncio.run(main.reject_oversized_upload(request, parser))

    assert response.status_code == 400
    assert b"ambiguo" in response.body


def test_single_content_length_continues_to_next_middleware(monkeypatch):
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
    request = make_request([(b"content-length", b"10")])

    async def next_handler(_request):
        return Response(status_code=202)

    response = asyncio.run(main.reject_oversized_upload(request, next_handler))

    assert response.status_code == 202
    assert slot.acquired == 1
    assert slot.released == 1


@pytest.mark.parametrize(
    "size,expected_status",
    [
        (main.MAX_BYTES + 1024 * 1024, 202),
        (main.MAX_BYTES + 1024 * 1024 + 1, 413),
    ],
)
def test_upload_content_length_enforces_exact_body_limit(size, expected_status, monkeypatch):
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
    request = make_request([(b"content-length", str(size).encode("ascii"))])

    async def next_handler(_request):
        return Response(status_code=202)

    response = asyncio.run(main.reject_oversized_upload(request, next_handler))

    assert response.status_code == expected_status
    if expected_status == 413:
        assert slot.acquired == 0
        assert slot.released == 0
    else:
        assert slot.acquired == 1
        assert slot.released == 1
