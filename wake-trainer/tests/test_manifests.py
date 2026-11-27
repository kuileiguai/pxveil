"""Manifests must land under the names icefall hardcodes.

The whole point of this stage is that we do not fork `finetune.py`, so the file
names and the lhotse fields are part of the contract.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from wake_trainer.jobs import Job
from wake_trainer.manifests import DEV_NAME, MUSAN_NAME, TRAIN_NAME, run

pytest.importorskip("lhotse")

from .conftest import write_wav  # noqa: E402


def _row(job: Job, name: str, role: str, text: str, speaker: str) -> dict:
    path = write_wav(job.path("positives") / name, seconds=1.0)
    return {
        "file": str(path.relative_to(job.root)),
        "role": role,
        "text": text,
        "speaker": speaker,
        "duration": 1.0,
    }


def test_writes_the_names_finetune_expects(job: Job):
    train_pos = _row(job, "a.wav", "positives", "你好小哈", "a")
    train_neg = _row(job, "n.wav", "negatives", "今天天气不错", "b")
    dev_pos = _row(job, "d.wav", "positives", "你好小哈", "c")

    (job.root / "augmented.json").write_text(
        json.dumps({"rows": [train_pos, train_neg]}, ensure_ascii=False), encoding="utf-8"
    )
    (job.root / "split.json").write_text(
        json.dumps({"dev": [dev_pos], "noise": []}, ensure_ascii=False), encoding="utf-8"
    )

    info = run(job)
    manifests = job.path("manifests")
    for name in (TRAIN_NAME, DEV_NAME, MUSAN_NAME):
        assert (manifests / name).is_file(), name
        assert (manifests / name).stat().st_size > 0
    assert info["train"] == 2
    assert info["dev"] == 1
    assert info["negative_seconds"] == 1.0
    assert "nihaowenwen" in TRAIN_NAME  # documented in README.txt next to it


def test_train_cuts_carry_text_and_speaker(job: Job):
    from lhotse import load_manifest

    train_pos = _row(job, "a.wav", "positives", "你好小哈", "alice")
    (job.root / "augmented.json").write_text(
        json.dumps({"rows": [train_pos]}, ensure_ascii=False), encoding="utf-8"
    )
    (job.root / "split.json").write_text(
        json.dumps({"dev": [train_pos], "noise": []}, ensure_ascii=False), encoding="utf-8"
    )
    run(job)

    cuts = load_manifest(str(job.path("manifests") / TRAIN_NAME))
    assert len(cuts) == 1
    cut = list(cuts)[0]
    assert cut.supervisions[0].text == "你好小哈"
    assert cut.supervisions[0].speaker == "alice"
    assert cut.duration == pytest.approx(1.0, abs=0.01)