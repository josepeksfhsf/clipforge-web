"""Concurrency regression for the process-local AI video quota."""
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

import ai_video


def test_ai_video_quota_is_atomic_under_concurrent_requests(monkeypatch):
    """Concurrent requests must never reserve more than the configured limit."""
    limit = 3
    attempts = 12
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", str(limit))
    monkeypatch.setattr(ai_video, "_CALLS", [])
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: 100.0)

    def reserve_slot(_):
        try:
            ai_video._take_slot()
            return "accepted"
        except HTTPException as error:
            assert error.status_code == 429
            return "limited"

    with ThreadPoolExecutor(max_workers=attempts) as pool:
        results = list(pool.map(reserve_slot, range(attempts)))

    assert results.count("accepted") == limit
    assert results.count("limited") == attempts - limit
    assert len(ai_video._CALLS) == limit
