"""Regression tests for rejecting uploads without a trustworthy Content-Length."""
import asyncio

import pytest
from starlette.requests import Request
from starlette.responses import Response

import main


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"content-length", b"chunked")],
        [(b"content-length", b"9" * 21)],
        [(b"content-length", "１２".encode("utf-8"))],
    ],
)
def test_upload_without_valid_content_length_is_rejected_before_body_parse(headers):
    called = False

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    }
    request = Request(scope, receive=receive)

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("unexpected", status_code=200)

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 411
    assert not called


@pytest.mark.parametrize("content_length", ["0", "123", "500000000"])
def test_upload_with_valid_content_length_reaches_next_middleware(content_length):
    called = False

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": [(b"content-length", content_length.encode("ascii"))],
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    }
    request = Request(scope, receive=receive)

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("accepted by guard", status_code=200)

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 200
    assert called


def test_upload_over_limit_is_rejected_before_next_middleware(monkeypatch):
    monkeypatch.setattr(main, "MAX_BYTES", 100)
    called = False

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": [(b"content-length", str(100 + 1024 * 1024 + 1).encode("ascii"))],
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    }
    request = Request(scope, receive=receive)

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("unexpected", status_code=200)

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 413
    assert not called


@pytest.mark.parametrize(
    "headers",
    [
        [(b"content-length", b"123"), (b"content-length", b"123")],
        [(b"content-length", b"123"), (b"content-length", b"999")],
    ],
)
def test_duplicate_content_length_is_rejected_before_next_middleware(headers):
    called = False

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    }
    request = Request(scope, receive=receive)

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("unexpected", status_code=200)

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 411
    assert not called


@pytest.mark.parametrize(
    "headers",
    [
        [(b"content-length", b"123"), (b"transfer-encoding", b"chunked")],
        [(b"transfer-encoding", b"chunked")],
        [(b"transfer-encoding", b"gzip, chunked")],
    ],
)
def test_upload_transfer_encoding_is_rejected_before_next_middleware(headers):
    called = False

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    }
    request = Request(scope, receive=receive)

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("unexpected", status_code=200)

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 411
    assert "Transfer-Encoding" in response.body.decode()
    assert not called

@pytest.mark.parametrize(
    ("content_length", "expected_status", "should_continue"),
    [
        (100 + 1024 * 1024, 200, True),
        (100 + 1024 * 1024 + 1, 413, False),
    ],
)
def test_upload_request_size_limit_boundary(
    monkeypatch, content_length, expected_status, should_continue
):
    monkeypatch.setattr(main, "MAX_BYTES", 100)
    called = False

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": [(b"content-length", str(content_length).encode("ascii"))],
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    }
    request = Request(scope, receive=receive)

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("accepted by guard", status_code=200)

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == expected_status
    assert called is should_continue

def test_upload_slot_is_released_when_downstream_middleware_raises(monkeypatch):
    import threading

    semaphore = threading.BoundedSemaphore(1)
    monkeypatch.setattr(main, "incoming_slots", semaphore)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": [(b"content-length", b"123")],
        "server": ("testserver", 80),
        "client": ("testclient", 12345),
    }
    request = Request(scope, receive=receive)

    async def call_next(_request):
        raise RuntimeError("simulated downstream failure")

    with pytest.raises(RuntimeError, match="simulated downstream failure"):
        asyncio.run(main.reject_oversized_upload(request, call_next))

    # The middleware's finally block must return its sole in-flight slot.
    assert semaphore.acquire(blocking=False)
    assert not semaphore.acquire(blocking=False)
    semaphore.release()

