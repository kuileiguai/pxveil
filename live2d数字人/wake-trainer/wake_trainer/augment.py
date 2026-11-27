"""Multiply the upload into something a model can learn from.

A handful of clips, even from several people, is one microphone in one room.
The variants below simulate the rest of the space: speaking faster or slower,
higher or lower, quieter, in a livelier room, through a laptop mic and through
an Opus link. Every one is deterministic given the seed, so a report can be
reproduced.

The chain order is the one that matters:

    速度/音高 → 频响整形 → 压缩 → 混响 → 噪声 → 编码

Changing speed first keeps the later stages honest about length; adding reverb
before noise means the noise is heard *in* the room rather than on top of it.
"""

from __future__ import annotations

import json
import os
import random
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ._corpus import _run
from .audio import has_filter, levels_db, opus_roundtrip, probe_duration
from .jobs import Job
from .negatives import load_synth
from .validate import load_split

CHANNELS = 1
RATE = 16000


def _build(src: Path, dst: Path, rng: random.Random, noise: Path | None, rir: Path | None) -> tuple[bool, str]:
    speed = rng.uniform(0.85, 1.15)
    semitones = rng.uniform(-2.0, 2.0)
    filters: list[str] = []

    if has_filter("rubberband"):
        filters.append(f"rubberband=tempo={speed:.3f}:pitch={2 ** (semitones / 12):.4f}")
    elif abs(semitones) > 0.2:
        # No rubberband: shift the sample rate for pitch, then correct the
        # length with atempo. This is the classic two-step and it is why the
        # fallback clamps to ±2 semitones — beyond that it sounds metallic.
        ratio = 2 ** (semitones / 12)
        filters.append(f"asetrate={int(RATE * ratio)}")
        filters.append(f"aresample={RATE}")
        filters.append(f"atempo={max(0.5, min(2.0, speed / ratio)):.3f}")
    elif abs(speed - 1.0) > 0.02:
        filters.append(f"atempo={max(0.5, min(2.0, speed)):.3f}")

    # The band a phone or laptop mic actually carries; most domain gap lives here.
    filters += ["highpass=f=90", "lowpass=f=7200"]
    filters.append("acompressor=threshold=-18dB:ratio=2.5:attack=8:release=180")
    filters.append(f"volume={rng.uniform(-3.0, 3.0):.1f}dB")

    args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src)]
    extra_input = rir or noise
    if extra_input is not None:
        args += ["-i", str(extra_input)]

    if rir is not None:
        # afir takes the impulse response as its *second* input: [signal][ir].
        chain = f"[0:a]{','.join(filters)}[s];[s][1:a]afir=dry=2:wet=4[out]"
        args += ["-filter_complex", chain, "-map", "[out]"]
    elif noise is not None:
        signal_db, _ = levels_db(src)
        noise_db, _ = levels_db(noise)
        snr = rng.uniform(5.0, 20.0)
        gain = max(-40.0, min(10.0, signal_db - snr - noise_db))
        chain = (
            f"[0:a]{','.join(filters)}[s];"
            f"[1:a]volume={gain:.1f}dB[n];"
            f"[s][n]amix=inputs=2:duration=first:normalize=0[out]"
        )
        args += ["-filter_complex", chain, "-map", "[out]"]
    else:
        args += ["-af", ",".join(filters)]

    args += ["-ar", str(RATE), "-ac", str(CHANNELS), "-c:a", "pcm_s16le", str(dst)]
    ok, error = _run(args)
    if ok and rng.random() < 0.30:
        opus_ok, opus_error = opus_roundtrip(dst)
        if not opus_ok:
            return False, opus_error
    return ok, error


def _rows(job: Job) -> list[dict]:
    split = load_split(job)
    synth = load_synth(job)
    rows: list[dict] = []
    for row in split["train"]:
        rows.append({**row, "source": "upload"})
    for row in split["negatives"]:
        rows.append({**row, "source": "upload"})
    for row in synth.get("positives", []):
        rows.append({**row, "source": "tts"})
    for row in synth.get("negatives", []):
        rows.append({**row, "source": "tts"})
    return rows


def run(job: Job) -> dict:
    rows = _rows(job)
    split = load_split(job)
    noise_files = [job.path(row["file"]) for row in split.get("noise", []) if job.path(row["file"]).is_file()]
    rir_files = [job.path(row["file"]) for row in split.get("rir", []) if job.path(row["file"]).is_file()]

    per_clip = int(job.option("augment_per_clip", 2))
    negative_variants = int(job.option("augment_negatives", 1))
    seed = int(job.option("seed", 13))
    out_dir = job.ensure("augmented")
    workers = int(job.option("workers", min(6, (os.cpu_count() or 2))))

    tasks: list[tuple[dict, int]] = []
    for row in rows:
        count = per_clip if row["role"] == "positives" else negative_variants
        for index in range(count):
            tasks.append((row, index))

    results: list[dict] = []
    failures: list[str] = []
    lock = threading.Lock()

    def work(task: tuple[dict, int]) -> None:
        row, index = task
        if job.cancelled:
            return
        source = job.path(row["file"])
        if not source.is_file():
            return
        rng = random.Random(f"{seed}:{row['file']}:{index}")
        stem = Path(row["file"]).stem
        target = out_dir / f"{stem}_aug{index}.wav"
        rir = rng.choice(rir_files) if rir_files else None
        noise = None if rir else (rng.choice(noise_files) if noise_files else None)
        ok, error = _build(source, target, rng, noise, rir)
        with lock:
            if not ok:
                failures.append(f"{row['file']}: {error}")
                return
            results.append(
                {
                    "file": str(target.relative_to(job.root)),
                    "role": row["role"],
                    "text": row.get("text") or "",
                    "speaker": row.get("speaker") or "spk",
                    "duration": round(probe_duration(target), 3),
                    "source": "augment",
                }
            )

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(work, tasks))

    # Originals go into the index too: the manifest stage should see one list.
    indexed = [
        {**row, "file": row["file"], "duration": float(row.get("duration") or 0)}
        for row in rows
    ]
    payload = {
        "rows": indexed + results,
        "failures": failures[:50],
        "config": {
            "per_clip": per_clip,
            "negative_variants": negative_variants,
            "noise_files": len(noise_files),
            "rir_files": len(rir_files),
            "rubberband": has_filter("rubberband"),
            "workers": workers,
        },
    }
    job.path("augmented.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    job.counts(augmented=len(results), augment_failed=len(failures))
    job.log(
        f"augment：生成 {len(results)} 条变体"
        f"（rubberband={'有' if payload['config']['rubberband'] else '无，降级为 atempo'}，"
        f"噪声 {len(noise_files)} 个，混响 {len(rir_files)} 个）"
    )
    if failures:
        job.log(f"augment：{len(failures)} 条失败，例：{failures[0]}")
    return payload


def load_augmented(job: Job) -> dict:
    path = job.path("augmented.json")
    if not path.is_file():
        raise FileNotFoundError("还没有 augment 产物，先跑 augment 阶段")
    return json.loads(path.read_text(encoding="utf-8"))