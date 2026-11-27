"""Write the manifests icefall reads, without patching icefall.

`finetune.py` hardcodes two file names under `--manifest-dir`:

    nihaowenwen_cuts_train.jsonl.gz
    nihaowenwen_cuts_dev.jsonl.gz

That name comes from the upstream recipe's demo wake word. Rather than fork the
recipe, this stage writes *our* cuts under those names — the datamodule only
cares about the path. The reader is warned in `README.txt` inside the manifest
directory so nobody mistakes it for the demo data.

`train_dataloaders` also loads `musan_cuts.jsonl.gz` for noise augmentation; if
the upload carried no `noise/`, a silent cut is written so the loader has
something valid to mux with.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .audio import probe_duration
from .augment import load_augmented
from .jobs import Job
from .validate import load_split

TRAIN_NAME = "nihaowenwen_cuts_train.jsonl.gz"
DEV_NAME = "nihaowenwen_cuts_dev.jsonl.gz"
MUSAN_NAME = "musan_cuts.jsonl.gz"


def _require_lhotse():
    try:
        import lhotse  # noqa: F401
    except Exception as error:  # noqa: BLE001
        raise RuntimeError(
            "manifests 需要 lhotse。训练依赖装了吗？"
            "（pip install lhotse，或 uv sync --extra train）"
        ) from error


def _write_cuts(rows: list[dict], job: Job, target: Path) -> int:
    from lhotse import CutSet, MonoCut, Recording, SupervisionSegment

    cuts = []
    for index, row in enumerate(rows):
        path = job.path(row["file"])
        if not path.is_file():
            continue
        utterance_id = f"{Path(row['file']).stem}-{index:06d}"
        try:
            recording = Recording.from_file(str(path), recording_id=utterance_id)
        except Exception as error:  # noqa: BLE001 - one bad file must not kill the job
            job.log(f"manifests：跳过 {row['file']}（{error}）")
            continue
        supervision = SupervisionSegment(
            id=utterance_id,
            recording_id=utterance_id,
            start=0.0,
            duration=recording.duration,
            text=row.get("text") or "",
            speaker=row.get("speaker") or "spk",
            channel=0,
        )
        cuts.append(
            MonoCut(
                id=utterance_id,
                start=0.0,
                duration=recording.duration,
                channel=0,
                supervisions=[supervision],
                recording=recording,
            )
        )
    CutSet.from_cuts(cuts).to_file(str(target))
    return len(cuts)


def _write_musan(noise_rows: list[dict], job: Job, target: Path) -> int:
    if noise_rows:
        return _write_cuts([{**row, "text": "", "speaker": "noise"} for row in noise_rows], job, target)
    # No noise uploaded: a valid but silent cut keeps the datamodule's mux step
    # working; it simply adds nothing.
    silent = job.path("manifests") / "silence_10s.wav"
    if not silent.is_file():
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "10",
                "-c:a", "pcm_s16le", str(silent),
            ],
            check=False,
        )
    return _write_cuts([{"file": str(silent.relative_to(job.root)), "text": "", "speaker": "noise"}], job, target)


def _kaldi(rows: list[dict], job: Job, target: Path) -> None:
    lines = []
    for index, row in enumerate(rows):
        path = job.path(row["file"])
        if not path.is_file():
            continue
        utterance_id = f"{Path(row['file']).stem}-{index:06d}"
        lines.append(f"{utterance_id}\t{path}\t{row.get('text') or ''}")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run(job: Job) -> dict:
    _require_lhotse()
    augmented = load_augmented(job)
    split = load_split(job)
    out = job.ensure("manifests")

    train_rows = [row for row in augmented["rows"] if row["role"] in ("positives", "negatives")]
    dev_rows = [row for row in split["dev"] if row["role"] == "positives"]
    if not train_rows:
        raise RuntimeError("训练集为空")
    if not dev_rows:
        # Only reachable with one speaker and a tiny upload; keep training alive
        # and let the report say the score is not trustworthy.
        dev_rows = train_rows[:1]

    train_count = _write_cuts(train_rows, job, out / TRAIN_NAME)
    dev_count = _write_cuts(dev_rows, job, out / DEV_NAME)
    musan_count = _write_musan(split.get("noise", []), job, out / MUSAN_NAME)

    _kaldi(train_rows, job, out / "train.wav_text.tsv")
    _kaldi(dev_rows, job, out / "dev.wav_text.tsv")
    (out / "README.txt").write_text(
        "nihaowenwen_cuts_* 是 icefall finetune.py 写死的文件名，这里装的是本任务的\n"
        f"唤醒词「{job.state['wake_word']}」的数据，不是上游 demo 的 你好问问。\n",
        encoding="utf-8",
    )

    info = {
        "train": train_count,
        "dev": dev_count,
        "musan": musan_count,
        "train_seconds": round(sum(float(row.get("duration") or 0) for row in train_rows), 1),
        "dev_seconds": round(sum(float(row.get("duration") or 0) for row in dev_rows), 1),
        "negative_seconds": round(
            sum(float(row.get("duration") or 0) for row in train_rows if row["role"] == "negatives"), 1
        ),
    }
    (out / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    job.log(
        f"manifests：train {train_count} 条（{info['train_seconds'] / 60:.1f} 分钟），"
        f"dev {dev_count} 条，musan {musan_count} 个"
    )
    return info