"""Drop what cannot be trained on, then split by speaker.

Two rules matter here:

* **Dedupe before counting.** People re-export the same take under a new name;
  duplicates inflate the clip count and leak between train and dev.
* **Split by speaker, never by file.** If the same voice appears in train and
  dev, the dev score measures memorisation, not recognition. With only one or
  two speakers there is no honest split — that is recorded as a warning and the
  report says so.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .audio import probe_duration, rms_db, sha1_of
from .ingest import load_ingest
from .jobs import Job

MIN_SECONDS = 0.35
MAX_SECONDS = 3.0
MIN_RMS_DB = -45.0
NEGATIVE_CHUNK_SECONDS = 10.0
DEV_FRACTION = 0.15
DEV_MIN_CLIPS = 10


def _chunk(path: Path, target_dir: Path, seconds: float = NEGATIVE_CHUNK_SECONDS) -> list[Path]:
    """Split a long negative into pieces icefall will accept (it drops >15 s)."""
    duration = probe_duration(path)
    if duration <= seconds * 1.2:
        return [path]
    target_dir.mkdir(parents=True, exist_ok=True)
    pattern = target_dir / f"{path.stem}_%03d.wav"
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(path),
            "-f", "segment", "-segment_time", str(seconds),
            "-c:a", "pcm_s16le", str(pattern),
        ],
        capture_output=True, text=True,
    )
    pieces = sorted(target_dir.glob(f"{path.stem}_*.wav"))
    if result.returncode != 0 or not pieces:
        return [path]
    path.unlink(missing_ok=True)
    return pieces


def _relative(job: Job, path: Path) -> str:
    return str(path.relative_to(job.root))


def validate(job: Job) -> dict:
    data = load_ingest(job)
    seen: set[str] = set()
    accepted: list[dict] = []
    rejected: list[dict] = []

    for row in data["rows"]:
        job.check_cancel()
        path = job.path(row["file"])
        if not path.is_file():
            continue
        digest = sha1_of(path)
        if digest in seen:
            rejected.append({**row, "reason": "重复"})
            continue
        seen.add(digest)
        duration = float(row.get("duration") or probe_duration(path))
        if row["role"] == "positives":
            if not (MIN_SECONDS <= duration <= MAX_SECONDS):
                rejected.append({**row, "reason": f"时长 {duration:.2f}s"})
                continue
            level = rms_db(path)
            if level < MIN_RMS_DB:
                rejected.append({**row, "reason": f"音量 {level:.0f}dB"})
                continue
        accepted.append({**row, "duration": round(duration, 3)})

    positives = [row for row in accepted if row["role"] == "positives"]
    negatives = [row for row in accepted if row["role"] == "negatives"]
    noise = [row for row in accepted if row["role"] == "noise"]
    rir = [row for row in accepted if row["role"] == "rir"]

    # Long negatives: icefall drops utterances over 15 s, and a 40-minute
    # recording would otherwise be one unusable cut.
    chunk_dir = job.ensure("negatives", "chunks")
    rebuilt: list[dict] = []
    for row in negatives:
        path = job.path(row["file"])
        pieces = _chunk(path, chunk_dir)
        for piece in pieces:
            rebuilt.append({
                **row,
                "file": _relative(job, piece),
                "duration": round(probe_duration(piece), 3),
            })
    negatives = rebuilt

    warnings: list[str] = []
    speakers = sorted({row.get("speaker") or "spk" for row in positives})
    if len(speakers) >= 3:
        # Deterministic: the alphabetically last speakers go to dev, which is
        # arbitrary but reproducible and never mixes a voice across the split.
        # Never hand more than a third of a small upload to dev: on 15 clips a
        # flat 10-clip target left one speaker to train on.
        target = max(DEV_MIN_CLIPS, round(len(positives) * DEV_FRACTION))
        target = min(target, max(1, len(positives) // 3))
        dev_speakers: list[str] = []
        for speaker in reversed(speakers):
            if len(dev_speakers) >= len(speakers) - 1:
                break
            if len(dev_speakers) >= 2 and sum(
                1 for row in positives if row.get("speaker") in dev_speakers
            ) >= target:
                break
            dev_speakers.append(speaker)
        dev = [row for row in positives if row.get("speaker") in dev_speakers]
        train = [row for row in positives if row.get("speaker") not in dev_speakers]
        if not train:
            dev_speakers = dev_speakers[:1]
            dev = [row for row in positives if row.get("speaker") in dev_speakers]
            train = [row for row in positives if row.get("speaker") not in dev_speakers]
    else:
        warnings.append(
            f"只有 {len(speakers)} 个说话人，无法按人切分 dev；评测分数会偏乐观。"
        )
        ordered = sorted(positives, key=lambda row: sha1_of(job.path(row["file"])))
        # Roughly DEV_FRACTION to dev, but always leave at least one clip for
        # training: a job with an empty train split cannot proceed at all.
        cut = min(max(1, round(len(ordered) * DEV_FRACTION)), max(0, len(ordered) - 1))
        dev, train = ordered[:cut], ordered[cut:]

    split = {
        "train": train,
        "dev": dev,
        "negatives": negatives,
        "noise": noise,
        "rir": rir,
        "rejected": rejected,
        "warnings": warnings,
        "speakers": {
            "total": len(speakers),
            "dev": sorted({row.get("speaker") or "spk" for row in dev}),
            "train": sorted({row.get("speaker") or "spk" for row in train}),
        },
    }
    job.path("split.json").write_text(json.dumps(split, ensure_ascii=False, indent=2), encoding="utf-8")
    job.counts(
        train=len(train),
        dev=len(dev),
        negatives=len(negatives),
        rejected=len(rejected),
    )
    for warning in warnings:
        job.log(f"注意：{warning}")
    job.log(
        f"validate：训练 {len(train)} 条 / 评测 {len(dev)} 条 / 负样本 {len(negatives)} 条，"
        f"丢弃 {len(rejected)} 条"
    )
    return split


def load_split(job: Job) -> dict:
    path = job.path("split.json")
    if not path.is_file():
        raise FileNotFoundError("还没有 validate 产物，先跑 validate 阶段")
    return json.loads(path.read_text(encoding="utf-8"))