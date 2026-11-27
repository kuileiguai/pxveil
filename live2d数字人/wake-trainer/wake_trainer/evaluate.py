"""Measure the model on the material the upload actually contains.

Two numbers decide whether a model ships:

* **召回率** — of the held-out clips (speakers never seen in training), how
  many wake the device.
* **每小时误唤醒** — how many times an hour of unrelated speech triggers it.
  A 99% recall model that fires at the TV is unusable; a 90% model that stays
  quiet is usually a better product.
* **近音词触发率** — how often a deliberately confusable phrase (`妮好小哈`,
  `你好小虾`) wakes it. Reported next to FA/h, never folded into it: a living
  room does not say those phrases, so counting them as false wakes would report
  dozens per hour for any model that still has a useful boundary.

The sweep exists because the two trade against each other through `score` and
`threshold`. Picking a single pair without looking at the curve is guessing.
"""

from __future__ import annotations

import json
import wave
from dataclasses import dataclass
from pathlib import Path

from .audio import vocabulary, word_tokens
from .jobs import Job
from .validate import load_split

CHUNK = 1600  # 100 ms, matching what the browser detector is fed
FLUSH_SECONDS = 0.5


@dataclass
class ModelFiles:
    tokens: Path
    encoder: Path
    decoder: Path
    joiner: Path


def pick_model(base: Path) -> ModelFiles:
    """Find the sherpa-onnx KWS files, preferring int8 like the deployment does."""

    def choose(kind: str) -> Path | None:
        int8 = sorted(base.glob(f"{kind}-*.int8.onnx"))
        if int8:
            return int8[0]
        plain = sorted(base.glob(f"{kind}-*.onnx"))
        return plain[0] if plain else None

    encoder, decoder, joiner = choose("encoder"), choose("decoder"), choose("joiner")
    tokens = base / "tokens.txt"
    if not (encoder and decoder and joiner and tokens.is_file()):
        raise FileNotFoundError(f"{base} 不是完整的 sherpa-onnx KWS 模型目录")
    return ModelFiles(tokens=tokens, encoder=encoder, decoder=decoder, joiner=joiner)


def read_wav(path: Path) -> tuple[list[float], int]:
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        raw = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError(f"{path} 不是 16-bit PCM")
    import numpy as np

    samples = np.frombuffer(raw, dtype=np.int16).astype("float32") / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, rate


class Spotter:
    """One sherpa-onnx keyword spotter bound to a (score, threshold) pair."""

    def __init__(self, files: ModelFiles, word: str, score: float, threshold: float, workdir: Path):
        import sherpa_onnx

        self.word = word
        vocab = vocabulary(files.tokens)
        parts = word_tokens(word, vocab)
        if not parts:
            raise ValueError(f"唤醒词「{word}」有字不在模型词表里，永远不可能命中")
        self.parts = parts
        keywords = workdir / f"keywords-{word}-{score}-{threshold}.txt"
        keywords.write_text(f"{' '.join(parts)} :{score} #{threshold} @{word}\n", encoding="utf-8")
        self.spotter = sherpa_onnx.KeywordSpotter(
            tokens=str(files.tokens),
            encoder=str(files.encoder),
            decoder=str(files.decoder),
            joiner=str(files.joiner),
            keywords_file=str(keywords),
            num_threads=1,
            provider="cpu",
        )

    def hit(self, samples, rate: int) -> bool:
        stream = self.spotter.create_stream()
        for offset in range(0, len(samples), CHUNK):
            stream.accept_waveform(rate, samples[offset : offset + CHUNK])
            while self.spotter.is_ready(stream):
                self.spotter.decode_stream(stream)
                if self.spotter.get_result(stream):
                    return True
        tail = [0.0] * int(rate * FLUSH_SECONDS)
        stream.accept_waveform(rate, tail)
        while self.spotter.is_ready(stream):
            self.spotter.decode_stream(stream)
            if self.spotter.get_result(stream):
                return True
        return False


def recommend(configs: list[dict], max_false_per_hour: float = 0.5) -> dict:
    """Best recall among configurations that stay under the false-alarm budget."""
    if not configs:
        return {}
    within = [row for row in configs if row["false_per_hour"] <= max_false_per_hour]
    if within:
        # Within budget: best recall wins; break ties towards the quieter and
        # more conservative (higher) threshold.
        best = max(within, key=lambda row: (row["recall"], -row["false_per_hour"], -row["threshold"]))
    else:
        # Nothing meets the budget. Recommending the loudest config would be
        # unusable in a living room, so recommend the quietest one and let the
        # report say the budget was missed.
        best = min(configs, key=lambda row: (row["false_per_hour"], -row["recall"]))
    return {
        "score": best["score"],
        "threshold": best["threshold"],
        "recall": best["recall"],
        "false_per_hour": best["false_per_hour"],
        "budget": max_false_per_hour,
        "met_budget": bool(within),
    }


def _metrics(detected: int, total: int, false_files: int, seconds: float) -> dict:
    hours = seconds / 3600 if seconds else 0.0
    return {
        "detected": detected,
        "total": total,
        "recall": round(detected / total, 3) if total else 0.0,
        "false_files": false_files,
        "hours": round(hours, 3),
        "false_per_hour": round(false_files / hours, 2) if hours else 0.0,
    }


def _eval_set(
    job: Job, max_negative_seconds: float, max_near_miss_clips: int = 120
) -> tuple[list[dict], list[dict], list[dict], float]:
    """Return (positives, ordinary_negatives, near_misses, negative_seconds).

    Ordinary speech (the upload's own `negatives/`, then synthesised sentences)
    is the only thing FA/h may be computed from — that is what a living room
    actually contains. Near-miss phrases are kept apart: they are precious as
    training data and they answer a different question ("does a similar phrase
    wake it"), but counting them as false wakes reports dozens per hour for any
    model that still has a boundary worth having.
    """
    split = load_split(job)
    positives = [row for row in split["dev"] if row["role"] == "positives"]

    negatives: list[dict] = []
    near_miss: list[dict] = []
    seconds = 0.0
    # The upload's own negatives come first: real microphones, real rooms.
    for row in split.get("negatives", []):
        if seconds >= max_negative_seconds:
            break
        negatives.append(row)
        seconds += float(row.get("duration") or 0)
    synth = job.path("synth.json")
    if synth.is_file():
        rows = json.loads(synth.read_text(encoding="utf-8")).get("negatives", [])
        for row in rows:
            if row.get("kind") == "near_miss":
                if len(near_miss) < max_near_miss_clips:
                    near_miss.append(row)
                continue
            if seconds >= max_negative_seconds:
                continue
            negatives.append(row)
            seconds += float(row.get("duration") or 0)
    return positives, negatives, near_miss, seconds


def evaluate_model(
    job: Job,
    base: Path,
    *,
    label: str,
    max_negative_seconds: float,
    scores: list[float],
    thresholds: list[float],
    max_near_miss_clips: int = 120,
) -> dict:
    files = pick_model(base)
    positives, negatives, near_miss, negative_seconds = _eval_set(
        job, max_negative_seconds, max_near_miss_clips
    )
    fa_basis = "speech"
    if not positives:
        raise ValueError("没有可用的 holdout 正样本")
    if not negatives:
        # No ordinary speech at all: report the near-miss rate as FA/h with a
        # flag, rather than refusing to evaluate. The number is pessimistic and
        # the report says so.
        if not near_miss:
            raise ValueError("没有负样本，算不出误唤醒率")
        negatives, near_miss, fa_basis = near_miss, [], "near_miss"
        negative_seconds = sum(float(row.get("duration") or 0) for row in negatives)

    workdir = job.ensure("report")
    loaded = [(row, read_wav(job.path(row["file"]))) for row in positives]
    negative_audio = [(row, read_wav(job.path(row["file"]))) for row in negatives]
    near_miss_audio = [(row, read_wav(job.path(row["file"]))) for row in near_miss]

    configs: list[dict] = []
    for score in scores:
        for threshold in thresholds:
            job.check_cancel()
            spotter = Spotter(files, job.state["wake_word"], score, threshold, workdir)
            detected = 0
            for _row, (samples, rate) in loaded:
                if spotter.hit(samples, rate):
                    detected += 1
            false_files = 0
            for _row, (samples, rate) in negative_audio:
                if spotter.hit(samples, rate):
                    false_files += 1
            metrics = _metrics(detected, len(loaded), false_files, negative_seconds)
            if near_miss_audio:
                triggered = sum(1 for _row, (samples, rate) in near_miss_audio if spotter.hit(samples, rate))
                metrics["near_miss_rate"] = round(triggered / len(near_miss_audio), 3)
            configs.append({"score": score, "threshold": threshold, **metrics})
            job.log(
                f"评测 {label} score={score} thr={threshold}："
                f"召回 {metrics['recall']:.1%} · 误唤醒 {metrics['false_per_hour']}/h"
                + (
                    f" · 近音词触发 {metrics['near_miss_rate']:.1%}"
                    if "near_miss_rate" in metrics
                    else ""
                )
            )

    parts = word_tokens(job.state["wake_word"], vocabulary(files.tokens))
    return {
        "label": label,
        "model": str(base),
        "keyword_parts": parts,
        "positives": {"count": len(loaded), "seconds": round(sum(len(s) / r for _, (s, r) in loaded), 1)},
        "negatives": {
            "count": len(negative_audio),
            "seconds": round(negative_seconds, 1),
            "fa_basis": fa_basis,
        },
        "near_miss": {
            "count": len(near_miss_audio),
            "seconds": round(sum(len(s) / r for _, (s, r) in near_miss_audio), 1),
        },
        "configs": configs,
        "recommended": recommend(configs),
    }


def run(job: Job) -> dict:
    max_negative_seconds = float(job.option("eval_negative_seconds", 600))
    scores = [float(value) for value in job.option("score_grid", [1.5, 2.0, 2.5])]
    thresholds = [float(value) for value in job.option("threshold_grid", [0.2, 0.3, 0.4])]
    near_miss_clips = int(job.option("eval_near_miss_clips", 120))

    results: dict = {"wake_word": job.state["wake_word"]}
    exported = job.path("export")
    if exported.is_dir() and any(exported.glob("*.onnx")):
        results["finetuned"] = evaluate_model(
            job, exported, label="finetuned",
            max_negative_seconds=max_negative_seconds, scores=scores, thresholds=thresholds,
            max_near_miss_clips=near_miss_clips,
        )
    else:
        job.log("没有 export 产物，只评测基座模型")

    base = job.option("base_model")
    if base:
        results["base"] = evaluate_model(
            job, Path(base).expanduser(), label="base",
            max_negative_seconds=max_negative_seconds, scores=scores, thresholds=thresholds,
            max_near_miss_clips=near_miss_clips,
        )

    if "finetuned" not in results and "base" not in results:
        raise ValueError("既没有 export 产物，也没有指定 --base-model，无法评测")

    job.path("report").mkdir(parents=True, exist_ok=True)
    job.path("report/eval.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    chosen = results.get("finetuned") or results.get("base")
    job.log(f"评测完成，推荐 score={chosen['recommended'].get('score')} "
            f"thr={chosen['recommended'].get('threshold')}")
    return results