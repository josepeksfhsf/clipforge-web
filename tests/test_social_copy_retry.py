"""Regression: failed social-copy generation must not poison the cache."""
import time

import pytest
from fastapi import HTTPException

import main


def test_social_copy_retries_after_provider_failure(monkeypatch):
    jid = "e" * 32
    main.jobs[jid] = {
        "status": "done",
        "clips": [{"name": "Short 1"}],
        "folder": ".",
        "created": time.time(),
        "copy_cache": {},
        "topic_hint": "tema de prueba",
    }
    calls = []
    expected = {"caption": "generado tras reintentar"}

    def flaky_copy(clip, platform, style, topic):
        calls.append((clip, platform, style, topic))
        if len(calls) == 1:
            raise RuntimeError("fallo simulado del proveedor")
        return expected

    monkeypatch.setattr(main, "create_social_copy", flaky_copy)
    params = {"number": 1, "platform": "youtube", "style": "intriga", "topic": "tema"}

    try:
        with pytest.raises(HTTPException) as failure:
            main.social_copy(jid, params)
        assert failure.value.status_code == 503
        assert main.jobs[jid]["copy_cache"] == {}

        assert main.social_copy(jid, params) == expected
        assert len(calls) == 2
        assert main.jobs[jid]["copy_cache"][(1, "youtube", "intriga", "tema")] == expected
    finally:
        main.jobs.pop(jid, None)
