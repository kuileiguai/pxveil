"""The scoring maths, tested without loading a model.

`evaluate_model` needs sherpa-onnx and real audio; the two decisions that can
actually be wrong — how a configuration is scored, and which one is recommended
— are pure functions, so they are tested directly.
"""

from __future__ import annotations

import json

from wake_trainer.evaluate import _eval_set, _metrics, recommend
from wake_trainer.jobs import Job


def test_metrics_convert_seconds_to_per_hour():
    row = _metrics(detected=9, total=10, false_files=2, seconds=1800)
    assert row["recall"] == 0.9
    assert row["hours"] == 0.5
    assert row["false_per_hour"] == 4.0


def test_metrics_tolerate_empty_input():
    row = _metrics(0, 0, 0, 0)
    assert row["recall"] == 0.0
    assert row["false_per_hour"] == 0.0


def _config(score: float, threshold: float, recall: float, fa: float) -> dict:
    return {"score": score, "threshold": threshold, "recall": recall, "false_per_hour": fa}


def test_recommend_prefers_recall_within_budget():
    configs = [
        _config(1.5, 0.2, 0.99, 3.0),   # best recall, far too noisy
        _config(2.0, 0.3, 0.95, 0.2),   # within budget
        _config(2.5, 0.4, 0.80, 0.0),
    ]
    chosen = recommend(configs, max_false_per_hour=0.5)
    assert chosen["score"] == 2.0
    assert chosen["threshold"] == 0.3
    assert chosen["met_budget"] is True


def test_recommend_falls_back_to_lowest_noise():
    configs = [
        _config(1.5, 0.2, 0.99, 8.0),
        _config(2.5, 0.4, 0.70, 2.0),
    ]
    chosen = recommend(configs, max_false_per_hour=0.5)
    assert chosen["met_budget"] is False
    assert chosen["false_per_hour"] == 2.0


def test_recommend_breaks_ties_without_crashing():
    configs = [
        _config(1.5, 0.2, 0.9, 0.1),
        _config(2.0, 0.3, 0.9, 0.1),
    ]
    chosen = recommend(configs)
    assert chosen["recall"] == 0.9
    assert recommend([]) == {}


def test_near_misses_never_enter_the_false_alarm_denominator(job: Job):
    """A living room does not say 妮好小哈; counting it as a false wake would
    report dozens per hour for any model that still discriminates."""

    def row(name: str, kind: str | None, seconds: float) -> dict:
        return {
            "file": f"tts/{name}.wav",
            "role": "negatives",
            "text": "妮好小哈" if kind == "near_miss" else "今天天气不错",
            "duration": seconds,
            "kind": kind,
        }

    (job.root / "split.json").write_text(
        json.dumps({"dev": [], "negatives": []}, ensure_ascii=False), encoding="utf-8"
    )
    (job.root / "synth.json").write_text(
        json.dumps(
            {
                "positives": [],
                "negatives": [
                    row("a", "near_miss", 1.5),
                    row("b", "near_miss", 1.5),
                    row("c", "sentence", 2.0),
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    positives, negatives, near_miss, seconds = _eval_set(job, 600)
    assert positives == []
    assert [item["file"] for item in negatives] == ["tts/c.wav"]
    assert [item["file"] for item in near_miss] == ["tts/a.wav", "tts/b.wav"]
    assert seconds == 2.0