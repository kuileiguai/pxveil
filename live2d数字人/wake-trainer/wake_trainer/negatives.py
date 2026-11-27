"""Fill in what the upload cannot provide on its own.

Two kinds of material are synthesised:

* **Positive supplements** — the same wake word in voices the upload does not
  contain. Speaker diversity is the single biggest lever on generalisation, and
  ten clips from a new voice are worth more than a hundred more from the voice
  you already have.
* **Negatives** — near-miss phrases (`你好小虾`, `妮好小哈`) plus everyday
  speech. Near-misses are what a false wake actually sounds like; generic
  sentences teach the model to stay quiet.

None of this replaces real recordings from the people who will use the product.
It widens the acoustic spread of a small upload, nothing more.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from .assess import load_assess
from .audio import near_miss_candidates
from .jobs import Job
from .tts import synthesise, voices

DATA = Path(__file__).parent / "data"


class NegativesError(RuntimeError):
    pass


def _sentences() -> list[str]:
    path = DATA / "sentences_zh.txt"
    if not path.is_file():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def plan(job: Job) -> tuple[list[dict], list[dict]]:
    """Return (positive_items, negative_items) before synthesis."""
    word = job.state["wake_word"]
    assess = load_assess(job)
    recommended = int((assess.get("recommended") or {}).get("tts_positive_clips") or 0)
    positive_count = min(int(job.option("max_tts_positives", 600)), max(0, recommended))
    negative_count = int(job.option("tts_negatives", 600))

    positives = [{"text": word, "role": "positives"} for _ in range(positive_count)]

    near_miss = near_miss_candidates(word, limit=16)
    sentences = _sentences()
    rng = random.Random(int(job.option("seed", 13)))
    negatives: list[dict] = []
    for index in range(negative_count):
        # 40% near-miss: these are the phrases that cause false wakes. A model
        # that only sees unrelated sentences learns "quiet is normal" without
        # learning where the boundary of this particular word is.
        #
        # The two kinds are tagged because they answer different questions.
        # `near_miss` trains the boundary and also measures "does a similar
        # phrase wake it"; `sentence` is ordinary speech and is the only thing
        # a false-alarm-per-hour figure may be computed from. A living room
        # does not say "妮好小哈", so counting those as false wakes would report
        # dozens per hour no matter how good the model is.
        if near_miss and (index % 5) < 2:
            negatives.append({"text": near_miss[index % len(near_miss)], "role": "negatives", "kind": "near_miss"})
        elif sentences:
            negatives.append({"text": sentences[rng.randrange(len(sentences))], "role": "negatives", "kind": "sentence"})
        elif near_miss:
            negatives.append({"text": near_miss[index % len(near_miss)], "role": "negatives", "kind": "near_miss"})
    return positives, negatives


def run(job: Job) -> dict:
    try:
        import edge_tts  # noqa: F401
    except Exception as error:  # noqa: BLE001
        raise NegativesError(
            "没有安装 edge-tts，无法自动生成负样本。"
            "请 pip install edge-tts，或在压缩包里提供 negatives/ 录音。"
        ) from error

    positives, negatives = plan(job)
    pool = voices()
    out_dir = job.ensure("tts")
    job.log(f"negatives：合成正样本 {len(positives)} 条、负样本 {len(negatives)} 条")

    def _run(items: list[dict], prefix: str) -> list[dict]:
        rows = synthesise(items, out_dir, prefix=prefix, seed=int(job.option("seed", 13)), voices_pool=pool)
        for row in rows:
            row["file"] = str(Path(row["file"]).relative_to(job.root))
        return rows

    positive_rows = _run(positives, "tts_pos") if positives else []
    job.progress("negatives", len(positive_rows), len(positives) + len(negatives), "正样本补充")
    negative_rows = _run(negatives, "tts_neg") if negatives else []
    job.progress("negatives", len(positive_rows) + len(negative_rows), len(positives) + len(negatives))

    # TTS occasionally emits a very long take for a short phrase; keep only what
    # the trainer will accept so counts in the report mean something.
    positive_rows = [row for row in positive_rows if 0.35 <= float(row.get("duration") or 0) <= 3.0]
    negative_rows = [row for row in negative_rows if float(row.get("duration") or 0) >= 0.3]

    if not negative_rows:
        raise NegativesError("负样本为空：TTS 不可用且压缩包里没有 negatives/ 录音")

    payload = {"positives": positive_rows, "negatives": negative_rows}
    job.path("synth.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    job.counts(tts_positives=len(positive_rows), tts_negatives=len(negative_rows))
    job.log(
        f"negatives：完成 正 {len(positive_rows)} 条 / 负 {len(negative_rows)} 条，"
        f"共 {sum(float(r['duration']) for r in negative_rows) / 60:.1f} 分钟负样本语音"
    )
    return payload


def load_synth(job: Job) -> dict:
    path = job.path("synth.json")
    if not path.is_file():
        return {"positives": [], "negatives": []}
    return json.loads(path.read_text(encoding="utf-8"))