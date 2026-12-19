"""Regression tests for the upload size guard before multipart parsing."""
import asyncio

import pytest
from starlette.requests import Request
from starlette.responses import Response

import main


def make_upload_request(content_length=None):
    headers = []
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/jobs",
            "raw_path": b"/api/jobs",
            "query_string": b"",
            "headers": headers,
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
        }
    )


@pytest.mark.parametrize(
    ("content_length", "expected_status"),
    [
        (None, 411),
        ("unknown", 411),
        (main.MAX_BYTES + 1024 * 1024 + 1, 413),
    ],
)
def test_upload_guard_rejects_invalid_or_oversized_length_before_endpoint(
    content_length, expected_status
):
    request = make_upload_request(content_length)
    downstream_called = False

    async def call_next(_request):
        nonlocal downstream_called
        downstream_called = True
        raise AssertionError("multipart endpoint must not run for rejected uploads")

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == expected_status
    assert downstream_called is False


def test_upload_guard_allows_exact_configured_request_limit_and_releases_slot():
    request = make_upload_request(main.MAX_BYTES + 1024 * 1024)
    downstream_called = False

    async def call_next(_request):
        nonlocal downstream_called
        downstream_called = True
        return Response(status_code=202)

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 202
    assert downstream_called is True
    assert main.incoming_slots.acquire(blocking=False) is True
    main.incoming_slots.release()


def test_upload_guard_releases_slot_when_downstream_raises():
    request = make_upload_request(main.MAX_BYTES + 1024 * 1024)

    async def call_next(_request):
        raise RuntimeError("downstream failed")

    with pytest.raises(RuntimeError, match="downstream failed"):
        asyncio.run(main.reject_oversized_upload(request, call_next))

    assert main.incoming_slots.acquire(blocking=False) is True
    main.incoming_slots.release()
