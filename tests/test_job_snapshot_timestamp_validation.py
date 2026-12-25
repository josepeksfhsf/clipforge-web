"""Reject corrupt and future-dated job snapshots during local recovery."""
import json
import time

import pytest

import main


@pytest.mark.parametrize(
    "created",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        "not-a-timestamp",
        10**1000,
        pytest.param(time.time() + 3600, id="future-dated"),
    ],
)
def test_restore_local_jobs_discards_invalid_timestamps(monkeypatch, tmp_path, created):
    job_id = "c" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    snapshot = {
        "status": "error",
        "progress": 0,
        "message": "Interrupted job",
        "created": created,
        "clips": [],
        "analysis": None,
        "topic_hint": "safe topic",
        "output_quality": "720",
    }
    (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "jobs", {})

    main._restore_local_jobs()

    assert job_id not in main.jobs
