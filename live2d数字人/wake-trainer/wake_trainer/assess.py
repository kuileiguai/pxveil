"""Is this upload enough to fine-tune on?

The honest answer matters more than a green check. Fine-tuning a single wake
word on three clips from one person produces a model that only recognises that
person, in that room, on that microphone — it will look excellent on the dev
split and fail in the lobby. Rather than pretend, this stage scores the upload
and says what to add.
"""

from __future__ import annotations

import json
import statistics

from .audio import levels_db, probe_duration
from .ingest import load_ingest
from .jobs import Job

# Thresholds come from the icefall KWS results and from what the TTS pipeline
# needs to reach comparable quality: speaker diversity dominates clip count.
OK_SPEAKERS = 8
OK_CLIPS = 80
WEAK_SPEAKERS = 3
WEAK_CLIPS = 20


def _stats(values: list[float]) -> dict:
    if not values:
        return {"min": 0, "max": 0, "mean": 0, "p50": 0}
    return {
        "min": round(min(values), 2),
        "max": round(max(values), 2),
        "mean": round(statistics.fmean(values), 2),
        "p50": round(statistics.median(values), 2),
    }


def assess(job: Job) -> dict:
    data = load_ingest(job)
    positives = [row for row in data["rows"] if row["role"] == "positives"]
    negatives = [row for row in data["rows"] if row["role"] == "negatives"]
    noise = [row for row in data["rows"] if row["role"] == "noise"]

    speakers: dict[str, int] = {}
    clipping = 0
    durations: list[float] = []
    for row in positives:
        job.check_cancel()
        speakers[row.get("speaker") or "spk"] = speakers.get(row.get("speaker") or "spk", 0) + 1
        durations.append(float(row.get("duration") or 0))
        _, peak = levels_db(job.path(row["file"]))
        if peak > -0.5:
            clipping += 1

    speaker_count = len(speakers)
    clip_count = len(positives)
    neg_seconds = sum(float(row.get("duration") or 0) for row in negatives)
    noise_seconds = sum(float(row.get("duration") or 0) for row in noise)

    verdict = "ok"
    reasons: list[str] = []
    if speaker_count <= 1:
        verdict = "weak"
        reasons.append("只有 1 个说话人：模型会只认这个人，换人基本唤不醒。")
    elif speaker_count < WEAK_SPEAKERS:
        verdict = "weak"
        reasons.append(f"只有 {speaker_count} 个说话人，建议至少 {OK_SPEAKERS} 个。")
    elif clip_count < WEAK_CLIPS:
        verdict = "weak"
        reasons.append(f"正样本只有 {clip_count} 条，建议至少 {OK_CLIPS} 条。")
    elif speaker_count < OK_SPEAKERS or clip_count < OK_CLIPS:
        verdict = "supplement"
        reasons.append(
            f"当前 {speaker_count} 人 / {clip_count} 条；补到 {OK_SPEAKERS} 人 / {OK_CLIPS} 条效果更稳。"
        )

    if clipping > max(1, clip_count * 0.1):
        reasons.append(f"{clipping} 条削波（录音过响），这部分会损失高频信息。")
    if neg_seconds < 600:
        reasons.append("负样本录音不足 10 分钟：误唤醒率只能靠自动生成的负样本估，置信度有限。")

    # How many TTS clips to add. TTS cannot replace a missing speaker's timbre
    # for the people who will actually use the product, but it does add the
    # acoustic variety a small upload lacks.
    missing_speakers = max(0, OK_SPEAKERS - speaker_count)
    recommended_tts = 0
    if verdict != "ok":
        recommended_tts = min(800, max(60, missing_speakers * 30))

    result = {
        "verdict": verdict,
        "reasons": reasons,
        "speakers": speaker_count,
        "clips": clip_count,
        "clips_per_speaker": dict(sorted(speakers.items(), key=lambda item: -item[1])[:20]),
        "durations": _stats(durations),
        "clipped": clipping,
        "negatives": {"clips": len(negatives), "seconds": round(neg_seconds, 1)},
        "noise": {"clips": len(noise), "seconds": round(noise_seconds, 1)},
        "recommended": {
            "tts_positive_clips": recommended_tts,
            # fa/h needs hours of continuous speech, not minutes.
            "negative_hours": round(max(0.5, 2.0 - neg_seconds / 3600), 2),
        },
    }
    job.path("assess.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for reason in reasons:
        job.log(f"数据体检：{reason}")
    job.log(
        f"assess：{verdict} · {speaker_count} 人 / {clip_count} 条 · "
        f"建议补 TTS {recommended_tts} 条"
    )
    return result


def load_assess(job: Job) -> dict:
    path = job.path("assess.json")
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))