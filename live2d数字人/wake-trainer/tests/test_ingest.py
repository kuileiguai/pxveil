"""Ingest must be dumb about content and strict about paths."""

from __future__ import annotations

import wave
import zipfile
from pathlib import Path

import pytest

from wake_trainer.ingest import IngestError, ingest
from wake_trainer.jobs import Job

from .conftest import write_wav


def _zip_with(tmp_path: Path, entries: dict[str, Path]) -> Path:
    archive = tmp_path / "wake.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        for name, source in entries.items():
            handle.write(source, name)
    return archive


def _sample_rate(path: Path) -> int:
    with wave.open(str(path), "rb") as handle:
        return handle.getframerate()


def test_roles_speakers_and_normalisation(tmp_path: Path, workdir: Path):
    good = write_wav(tmp_path / "a.wav", seconds=1.0)
    neg = write_wav(tmp_path / "b.wav", seconds=2.0, tone=220)
    archive = _zip_with(
        tmp_path,
        {
            "positives/zhang_01.wav": good,
            "positives/li_02.wav": write_wav(tmp_path / "c.wav", tone=660),
            "negatives/random_sentence.wav": neg,
            "loose.wav": write_wav(tmp_path / "d.wav", tone=880),
        },
    )
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    result = ingest(job)

    assert result["counters"]["positives"] == 3
    assert result["counters"]["negatives"] == 1

    positives = [row for row in result["rows"] if row["role"] == "positives"]
    speakers = {row["speaker"] for row in positives}
    assert speakers == {"zhang", "li", "loose"}

    for row in positives:
        path = job.path(row["file"])
        assert path.is_file()
        assert _sample_rate(path) == 16000
        assert row["text"] == "你好小哈"


def test_zip_slip_is_rejected(tmp_path: Path, workdir: Path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("../escape.wav", b"not really audio")
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    with pytest.raises(IngestError, match="越界路径"):
        ingest(job)


def test_no_audio_is_an_error(tmp_path: Path, workdir: Path):
    archive = tmp_path / "empty.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("readme.txt", "hello")
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    with pytest.raises(IngestError, match="没有可识别"):
        ingest(job)


def test_nothing_but_noise_is_an_error(tmp_path: Path, workdir: Path):
    archive = _zip_with(tmp_path, {"noise/room.wav": write_wav(tmp_path / "n.wav")})
    job = Job.create(workdir, {"wake_word": "你好小哈", "audio": str(archive)})
    with pytest.raises(IngestError, match="没有任何正样本"):
        ingest(job)