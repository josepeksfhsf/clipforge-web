"""Regression tests for pre-parse AI video request size limits."""
from fastapi.testclient import TestClient
import main


def test_ai_video_rejects_oversized_body_before_json_parsing():
    # Invalid JSON on purpose: a 413 proves the middleware rejects it before FastAPI parsing.
    body = b"{" + b"x" * (16 * 1024)
    with TestClient(main.app) as client:
        response = client.post(
            "/api/ai-video",
            content=body,
            headers={"content-type": "application/json"},
        )
    assert response.status_code == 413
    assert "16 KiB" in response.json()["detail"]


def test_ai_video_small_body_reaches_endpoint_validation():
    # The test environment has no Replicate credentials; 503 proves the body
    # passed the size middleware and reached the endpoint's configuration check.
    with TestClient(main.app) as client:
        response = client.post(
            "/api/ai-video",
            json={"prompt": "A short cinematic scene"},
        )
    assert response.status_code == 503
    assert "no está configurado" in response.json()["detail"]


def test_ai_video_rejects_duplicate_content_length_headers_before_json_parsing():
    import asyncio
    from starlette.requests import Request
    from starlette.responses import Response

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    for headers in (
        [(b"content-length", b"2"), (b"content-length", b"2")],
        [(b"content-length", b"2"), (b"content-length", b"20000")],
    ):
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/ai-video",
            "raw_path": b"/api/ai-video",
            "query_string": b"",
            "headers": headers,
            "server": ("testserver", 80),
            "client": ("testclient", 12345),
        }
        request = Request(scope, receive=receive)
        called = False

        async def call_next(_request):
            nonlocal called
            called = True
            return Response("unexpected", status_code=200)

        response = asyncio.run(main.reject_oversized_upload(request, call_next))
        assert response.status_code == 411
        assert not called


def test_ai_video_rejects_transfer_encoding_before_json_parsing():
    import asyncio
    from starlette.requests import Request
    from starlette.responses import Response

    async def receive():
        return {"type": "http.request", "body": b"{}", "more_body": False}

    for headers in (
        [(b"content-length", b"2"), (b"transfer-encoding", b"chunked")],
        [(b"transfer-encoding", b"chunked")],
    ):
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/ai-video",
            "raw_path": b"/api/ai-video",
            "query_string": b"",
            "headers": headers,
            "server": ("testserver", 80),
            "client": ("testclient", 12345),
        }
        request = Request(scope, receive=receive)
        called = False

        async def call_next(_request):
            nonlocal called
            called = True
            return Response("unexpected", status_code=200)

        response = asyncio.run(main.reject_oversized_upload(request, call_next))
        assert response.status_code == 411
        assert "Transfer-Encoding" in response.body.decode()
        assert not called
