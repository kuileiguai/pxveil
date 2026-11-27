"""Job state survives a process restart, and cancel is a real checkpoint."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wake_trainer.jobs import Cancelled, Job


def test_roundtrip(job: Job):
    job.counts(positives=3)
    job.mark_done("ingest")
    reloaded = Job.load(job.root)
    assert reloaded.state["counts"]["positives"] == 3
    assert reloaded.done("ingest")
    assert reloaded.summary()["next_stage"] == "assess"


def test_cancel_flag_raises(job: Job):
    job.check_cancel()
    job.cancel()
    with pytest.raises(Cancelled):
        job.check_cancel()
    assert Job.load(job.root).cancelled


def test_log_is_appended(job: Job):
    job.log("第一条")
    job.log("第二条")
    tail = Job.load(job.root).tail(5)
    assert "第一条" in tail[-2]
    assert "第二条" in tail[-1]


def test_state_file_is_valid_json_after_every_save(job: Job):
    for index in range(5):
        job.counts(step=index)
    payload = json.loads((Path(job.root) / "job.json").read_text(encoding="utf-8"))
    assert payload["counts"]["step"] == 4