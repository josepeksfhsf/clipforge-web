"""Regression tests for rejecting unsafe upload requests before form parsing."""
import asyncio
from types import SimpleNamespace

import pytest

import main


def request_with_headers(headers):
    return SimpleNamespace(
        method="POST",
        url=SimpleNamespace(path="/api/jobs"),
        headers=headers,
    )


@pytest.mark.parametrize(
    ("headers", "expected_status"),
    [
        ({}, 411),
        ({"content-length": "chunked"}, 411),
        ({"content-length": "9" * 21}, 411),
        ({"content-length": str(main.MAX_BYTES + 1024 * 1024 + 1)}, 413),
    ],
)
def test_upload_guard_rejects_invalid_or_oversized_lengths_before_parsing(
    headers, expected_status
):
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return SimpleNamespace(status_code=200)

    response = asyncio.run(
        main.reject_oversized_upload(request_with_headers(headers), call_next)
    )

    assert response.status_code == expected_status
    assert called is False


def test_upload_guard_releases_slot_after_downstream_exception():
    async def call_next(_request):
        raise RuntimeError("synthetic downstream failure")

    with pytest.raises(RuntimeError, match="synthetic downstream failure"):
        asyncio.run(
            main.reject_oversized_upload(
                request_with_headers({"content-length": "100"}),
                call_next,
            )
        )

    # The middleware's finally block must release the reservation.
    assert main.incoming_slots.acquire(blocking=False)
    main.incoming_slots.release()


def test_upload_guard_rejects_when_all_concurrency_slots_are_busy(monkeypatch):
    class SaturatedSlots:
        def acquire(self, blocking=False):
            assert blocking is False
            return False

    monkeypatch.setattr(main, "incoming_slots", SaturatedSlots())
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return SimpleNamespace(status_code=200)

    response = asyncio.run(
        main.reject_oversized_upload(
            request_with_headers({"content-length": "100"}),
            call_next,
        )
    )

    assert response.status_code == 503
    assert called is False
