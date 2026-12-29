"""Regression: failed social-copy generation must not poison the cache."""
import time
import threading
from concurrent.futures import ThreadPoolExecutor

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


def test_waiting_copy_request_retries_after_first_provider_failure(monkeypatch):
    """A failed first caller must release the per-job lock for a waiting retry."""
    jid = "f" * 32
    main.jobs[jid] = {
        "status": "done",
        "clips": [{"name": "Short 1"}],
        "folder": ".",
        "created": time.time(),
        "copy_cache": {},
        "topic_hint": "tema de prueba",
    }
    provider_entered = threading.Event()
    allow_failure = threading.Event()
    calls = []
    expected = {"caption": "resultado del segundo intento"}

    def flaky_copy(clip, platform, style, topic):
        calls.append(topic)
        if len(calls) == 1:
            provider_entered.set()
            assert allow_failure.wait(timeout=3)
            raise RuntimeError("fallo temporal simulado")
        return expected

    monkeypatch.setattr(main, "create_social_copy", flaky_copy)
    params = {"number": 1, "platform": "youtube", "style": "intriga", "topic": "tema"}

    def invoke():
        return main.social_copy(jid, params)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(invoke)
            assert provider_entered.wait(timeout=3)
            second = pool.submit(invoke)
            allow_failure.set()
            with pytest.raises(HTTPException) as failure:
                first.result(timeout=3)
            assert failure.value.status_code == 503
            assert second.result(timeout=3) == expected

        assert calls == ["tema", "tema"]
        assert main.jobs[jid]["copy_cache"][(1, "youtube", "intriga", "tema")] == expected
    finally:
        allow_failure.set()
        main.jobs.pop(jid, None)
