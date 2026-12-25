"""Regression tests for non-regular job snapshot files."""
import json
import os
import time

import main


def _snapshot():
    return {
        "status": "error",
        "progress": 0,
        "message": "safe fixture",
        "created": time.time(),
        "clips": [],
        "analysis": None,
        "topic_hint": "safe",
        "output_quality": "720",
    }


def test_restore_rejects_fifo_snapshot_without_blocking(monkeypatch, tmp_path):
    root = tmp_path / "root"
    folder = root / ("d" * 32)
    folder.mkdir(parents=True)
    fifo = folder / "status.json"
    os.mkfifo(fifo)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})

    main._restore_local_jobs()

    assert fifo.is_fifo()
    assert folder.name not in main.jobs
