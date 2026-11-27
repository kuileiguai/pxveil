"""Training corpus generation: `/admin/api/dataset/...`.

Wraps `server.dataset`: plan a batch, list near-miss words, run a job on a
worker thread, poll it, cancel it, and download the finished zip. Jobs run one
at a time on purpose — they are billed per character, and a parallel batch keeps
spending after the operator has already cancelled.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .. import dataset, providers
from ..providers.base import ProviderError
from ..runtime import (
    DATASET_JOBS,
    DATASET_LOCK,
    DATASET_ROOT,
    dataset_config,
    dataset_voices,
    public_provider,
    store,
)

router = APIRouter()

# ---------------------------------------------------------------- dataset (训练数据)


class DatasetConfigIn(BaseModel):
    config: dict[str, Any] | None = None


class DatasetGenerateIn(BaseModel):
    config: dict[str, Any] | None = None
    seed: int | None = None


class DatasetWordsIn(BaseModel):
    wakeWords: list[str] = []
    providerId: str | None = None
    count: int = 16


@router.get("/admin/api/dataset")
async def get_dataset():
    config = dataset_config()
    plans = dataset.plan_clips(config, dataset_voices(config))
    return {
        "config": config,
        "voices": dataset_voices(config),
        "estimate": dataset.estimate(plans),
        "ffmpeg": dataset.have_ffmpeg(),
        "providers": [
            public_provider(item) for item in store.providers("tts").values()
        ],
    }


@router.patch("/admin/api/dataset")
async def update_dataset(body: DatasetConfigIn):
    current = dataset_config()
    merged = dataset.merge_config(current, body.config or {})
    store.put("dataset", "config", merged)
    plans = dataset.plan_clips(merged, dataset_voices(merged))
    return {
        "ok": True,
        "config": merged,
        "estimate": dataset.estimate(plans),
    }


@router.post("/admin/api/dataset/plan")
async def plan_dataset(body: DatasetConfigIn):
    """Dry run: how many clips and characters this configuration implies."""
    config = dataset.merge_config(dataset_config(), body.config or {})
    voices = dataset_voices(config)
    plans = dataset.plan_clips(config, voices)
    return {
        "voices": voices,
        "estimate": dataset.estimate(plans),
        "sample": [plan.as_dict() for plan in plans[:12]],
        "ffmpeg": dataset.have_ffmpeg(),
    }


@router.post("/admin/api/dataset/near-miss")
async def dataset_near_miss(body: DatasetWordsIn):
    """Near-miss negatives for one wake word: LLM first, pinyin table second."""
    word = next((str(item).strip() for item in body.wakeWords if str(item).strip()), "")
    if not word:
        raise HTTPException(status_code=422, detail="wakeWords 至少要有一个词")
    count = max(4, min(40, int(body.count or 16)))

    fallback = dataset.near_miss_candidates(word, count)
    provider = store.provider(body.providerId) if body.providerId else None
    if provider is None:
        provider = next(
            (item for item in store.providers("llm").values() if providers.usable(item)),
            None,
        )
    if provider is None:
        return {"words": fallback, "source": "pinyin"}

    prompt = dataset.NEAR_MISS_PROMPT.format(word=word, count=count)
    try:
        reply = await asyncio.to_thread(
            lambda: "".join(
                providers.chat_stream(
                    provider,
                    [{"role": "user", "content": prompt}],
                    temperature=1.0,
                    max_tokens=800,
                )
            )
        )
    except ProviderError as error:
        return {"words": fallback, "source": "pinyin", "error": str(error)}

    words = dataset.parse_llm_words(reply)
    merged: list[str] = []
    for item in words + fallback:
        if item and item not in merged and item != word:
            merged.append(item)
    return {"words": merged[:count], "source": "llm" if words else "pinyin"}


def _dataset_synthesize(plan: dataset.ClipPlan):
    provider = store.provider(plan.provider_id)
    if provider is None:
        raise ProviderError(f"供应商不存在：{plan.provider_id}")
    native, residual = providers.native_variation(
        provider,
        speed=plan.speed,
        pitch=plan.pitch,
        volume=plan.volume,
    )
    # Record what ffmpeg still owes before the call, so a failed clip's row and
    # a successful one describe the same split.
    plan.residual = residual
    return providers.synthesize(
        provider,
        plan.text,
        voice=plan.voice,
        emotion=plan.emotion,
        speed=native.get("speed"),
        pitch=native.get("pitch"),
        volume=native.get("volume"),
    )


def _dataset_transcribe(path: Path) -> str:
    """ASR round-trip gate: a mispronounced clip must not enter the dataset."""
    provider = next(
        (item for item in store.providers("asr").values() if providers.usable(item)),
        None,
    )
    if provider is None:
        raise ProviderError("没有可用的识别供应商")
    result = providers.transcribe(provider, path.read_bytes(), "audio/wav", name=path.name)
    return result.text


def _dataset_worker(job: dataset.JobState, config: dict[str, Any]) -> None:
    quality = config.get("quality") or {}
    transcribe = _dataset_transcribe if quality.get("asrCheck", True) else None
    try:
        dataset.run_job(
            job,
            synthesize=_dataset_synthesize,
            transcribe=transcribe,
            should_stop=lambda: job.cancelled,
        )
    except Exception as error:  # a crashed job must not wedge the UI
        job.stage = "error"
        job.message = f"任务失败：{error}"
        job.finished = time.time()


@router.post("/admin/api/dataset/generate")
async def generate_dataset(body: DatasetGenerateIn):
    config = dataset.merge_config(dataset_config(), body.config or {})
    if not dataset.have_ffmpeg():
        raise HTTPException(status_code=422, detail="需要 ffmpeg 才能生成训练数据")
    voices = dataset_voices(config)
    if not voices:
        raise HTTPException(status_code=422, detail="没有可用的 TTS 音色：先配一个语音供应商")

    plans = dataset.plan_clips(config, voices, seed=body.seed)
    if not plans:
        raise HTTPException(status_code=422, detail="配置没有产出任何一条数据，检查唤醒词和音色")

    with DATASET_LOCK:
        running = [job for job in DATASET_JOBS.values() if job.stage not in ("done", "cancelled", "error")]
        if running:
            raise HTTPException(status_code=409, detail="已有生成任务在跑，先等它结束或取消")
        job_id = f"ds-{uuid.uuid4().hex[:8]}"
        root = DATASET_ROOT / job_id
        root.mkdir(parents=True, exist_ok=True)
        job = dataset.JobState(id=job_id, config=config, plans=plans, root=root, total=len(plans))
        DATASET_JOBS[job_id] = job

    threading.Thread(
        target=_dataset_worker, args=(job, config), name=f"dataset-{job_id}", daemon=True
    ).start()
    return {"ok": True, "job": job.snapshot(), "estimate": dataset.estimate(plans)}


@router.get("/admin/api/dataset/jobs")
async def list_dataset_jobs():
    return {
        "jobs": [
            {**job.snapshot(), "created": job.started}
            for job in sorted(DATASET_JOBS.values(), key=lambda item: item.started, reverse=True)
        ][:20]
    }


@router.get("/admin/api/dataset/jobs/{job_id}")
async def get_dataset_job(job_id: str):
    job = DATASET_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="没有这个任务")
    return {"job": job.snapshot(), "rows": job.rows[-12:]}


@router.post("/admin/api/dataset/jobs/{job_id}/cancel")
async def cancel_dataset_job(job_id: str):
    job = DATASET_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="没有这个任务")
    job.cancelled = True
    return {"ok": True, "job": job.snapshot()}


@router.get("/admin/api/dataset/jobs/{job_id}/download")
async def download_dataset_job(job_id: str):
    job = DATASET_JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="没有这个任务")
    if not job.archive:
        raise HTTPException(status_code=409, detail="还没有可下载的压缩包")
    path = job.root.with_suffix(".zip")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="压缩包已不在磁盘上")
    return FileResponse(path, media_type="application/zip", filename=path.name)
