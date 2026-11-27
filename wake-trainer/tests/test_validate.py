"""Validation decides what train/dev look like, so its rules are tested."""

from __future__ import annotations

import zipfile
from pathlib import Path

from wake_trainer.ingest import ingest
from wake_trainer.jobs import Job
from wake_trainer.validate import validate

from .conftest import write_wav


def _archive(tmp_path: Path, speakers: dict[str, int]) -> Path:
    archive = tmp_path / "wake.zip"
    counter = 0
    with zipfile.ZipFile(archive, "w") as handle:
        for speaker, count in speakers.items():
            for index in range(count):
                counter += 1
                source = write_wav(tmp_path / f"{speaker}_{index}.wav", seconds=1.0, tone=400 + counter)
                handle.write(source, f"positives/{speaker}_{index}.wav")
        # A duplicate of the first clip, under a different name.
        handle.write(tmp_path / f"{next(iter(speakers))}_0.wav", "positives/duplicate.wav")
    return archive


def test_dedupes_and_splits_by_speaker(tmp_path: Path, workdir: Path):
    archive = _archive(tmp_path, {"a": 6, "b": 5, "c": 4})
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    ingest(job)
    split = validate(job)

    assert any(row["reason"] == "重复" for row in split["rejected"])
    train_speakers = {row["speaker"] for row in split["train"]}
    dev_speakers = {row["speaker"] for row in split["dev"]}
    assert dev_speakers, "至少要有 holdout"
    assert not (train_speakers & dev_speakers), "同一个人不能同时出现在训练和评测里"
    assert split["train"], "训练集不能为空"


def test_small_upload_keeps_most_of_itself_for_training(tmp_path: Path, workdir: Path):
    """15 clips over 5 speakers used to send 12 to dev and leave one voice to train."""
    archive = _archive(tmp_path, {"a": 3, "b": 3, "c": 3, "d": 3, "e": 3})
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    ingest(job)
    split = validate(job)

    train = len(split["train"])
    dev = len(split["dev"])
    assert train > dev, (train, dev)
    assert len({row["speaker"] for row in split["train"]}) >= 3


def test_one_speaker_warns_but_continues(tmp_path: Path, workdir: Path):
    archive = _archive(tmp_path, {"solo": 12})
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    ingest(job)
    split = validate(job)

    assert split["train"] and split["dev"]
    assert any("按人切分" in warning for warning in split["warnings"])


def test_short_clips_are_rejected(tmp_path: Path, workdir: Path):
    archive = tmp_path / "wake.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.write(write_wav(tmp_path / "good.wav", 1.0), "positives/good.wav")
        handle.write(write_wav(tmp_path / "tiny.wav", 0.1), "positives/tiny.wav")
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    ingest(job)
    split = validate(job)

    assert any("时长" in row["reason"] for row in split["rejected"])
    assert [row["file"] for row in split["train"]][0].endswith("good.wav")