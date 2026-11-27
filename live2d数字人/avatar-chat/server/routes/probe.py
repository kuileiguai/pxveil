"""Provider test benches: `/admin/api/providers/{id}/synth|transcribe|chat`.

The old 测试 button only proves a credential works. These three let an operator
actually exercise a vendor — hear a clip, read a transcript, watch a reply
stream — with exactly the knobs that vendor honours.

Every knob is declared by the vendor's `TestSchema`, so this module never names
a vendor: it clamps whatever arrives against the schema and drops what the
vendor did not declare. Adding a vendor needs no change here.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import providers
from ..providers.base import ProviderError
from ..runtime import store

router = APIRouter()


def _vendor(provider_id: str, kind: str):
    record = store.provider(provider_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个供应商")
    vendor = providers.vendor_of(record)
    if vendor is None:
        raise HTTPException(status_code=422, detail="这个供应商类型已不可用，删掉重配吧")
    if vendor.kind != kind:
        raise HTTPException(status_code=422, detail=f"这不是{kind}供应商")
    if not providers.usable(record):
        raise HTTPException(status_code=422, detail="这个供应商当前不可用：检查密钥、启用状态或依赖")
    return record, vendor


def _knobs(schema, values: dict[str, Any]) -> dict[str, Any]:
    """Keep only declared params, each clamped into the vendor's own range.

    `schema` is per record, not per vendor: 百炼 一张卡片里四族模型的参数并不
    相同，传厂商默认表会把 qwen3 不认的滑块也发过去。
    """
    out: dict[str, Any] = {}
    for param in schema.params:
        if param.key not in values or values[param.key] in (None, ""):
            continue
        raw = values[param.key]
        if param.unit == "enum":
            allowed = {str(option[0]) for option in param.options}
            text_value = str(raw)
            if text_value in allowed:
                out[param.key] = text_value
            continue
        out[param.key] = param.clamp(raw)
    return out


class SynthIn(BaseModel):
    text: str = ""
    voice: str | None = None
    params: dict[str, Any] = {}


@router.post("/admin/api/providers/{provider_id}/synth")
async def synth_test(provider_id: str, body: SynthIn):
    """One clip, with this vendor's real speed / volume / pitch / emotion."""
    record, vendor = _vendor(provider_id, "tts")
    text_value = (body.text or "").strip()
    if not text_value:
        raise HTTPException(status_code=422, detail="先写点要合成的文本")
    if len(text_value) > 600:
        raise HTTPException(status_code=422, detail="测试文本请控制在 600 字以内")
    schema = providers.schema_for(record)
    knobs = _knobs(schema, body.params or {})
    voice = (body.voice or "").strip() or None

    def run():
        return providers.synthesize(record, text_value, voice=voice, **knobs)

    started = time.time()
    try:
        clip = await asyncio.to_thread(run)
    except ProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    if clip is None:
        raise HTTPException(status_code=502, detail="合成没有返回音频，检查音色 id 与模型名")
    return {
        "ok": True,
        "url": f"/api/audio/{clip.path.name}",
        "duration": round(clip.duration, 3),
        "sampleRate": clip.sample_rate,
        "elapsed": round(time.time() - started, 3),
        "params": knobs,
        "voice": voice,
    }


@router.post("/admin/api/providers/{provider_id}/transcribe")
async def transcribe_test(
    provider_id: str,
    file: UploadFile = File(...),
    language: str = Query(""),
    hotwords: str = Query(""),
    context: str = Query(""),
):
    """One audio file against this vendor, not against a stage's binding."""
    record, vendor = _vendor(provider_id, "asr")
    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=422, detail="音频文件是空的")
    if len(payload) > 25 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="测试音频请控制在 25MB 以内")

    words = [item.strip() for item in hotwords.replace("，", ",").split(",") if item.strip()]
    prior = [{"role": "user", "content": context.strip()}] if context.strip() else []
    knobs = _knobs(providers.schema_for(record), {"language": language})
    try:
        result = await asyncio.to_thread(
            providers.transcribe,
            record,
            payload,
            file.content_type,
            language=knobs.get("language") or None,
            hotwords=words if providers.schema_for(record).hotwords else [],
            context=prior if providers.schema_for(record).context else [],
            name=file.filename or "",
        )
    except ProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    return {
        "ok": True,
        "text": result.text,
        "language": result.language,
        "duration": result.duration,
        "sentences": result.sentences,
        "elapsed": result.elapsed,
        "hotwords": words,
    }


class ChatIn(BaseModel):
    messages: list[dict[str, str]] = []
    system: str | None = None
    params: dict[str, Any] = {}


@router.post("/admin/api/providers/{provider_id}/chat")
async def chat_test(provider_id: str, body: ChatIn):
    """Stream a reply straight from the vendor: no persona, no knowledge base."""
    record, vendor = _vendor(provider_id, "llm")
    messages = [
        {"role": str(item.get("role") or "user"), "content": str(item.get("content") or "")}
        for item in body.messages
        if str(item.get("content") or "").strip()
    ]
    if not messages:
        raise HTTPException(status_code=422, detail="先说点什么")
    if body.system and body.system.strip():
        messages.insert(0, {"role": "system", "content": body.system.strip()})
    knobs = _knobs(providers.schema_for(record), body.params or {})
    temperature = float(knobs.get("temperature", 0.8))
    max_tokens = int(knobs.get("maxTokens", 512))

    def event(kind: str, **fields: Any) -> str:
        return f"event: {kind}\ndata: {json.dumps({'type': kind, **fields}, ensure_ascii=False)}\n\n"

    async def stream():
        started = time.time()
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def produce() -> None:
            try:
                for piece in providers.chat_stream(
                    record, messages, temperature=temperature, max_tokens=max_tokens
                ):
                    loop.call_soon_threadsafe(queue.put_nowait, ("delta", piece))
            except Exception as error:
                loop.call_soon_threadsafe(queue.put_nowait, ("error", str(error)))
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

        task = asyncio.create_task(asyncio.to_thread(produce))
        yield event("start", providerId=provider_id, params=knobs)
        pieces = 0
        try:
            while True:
                kind, value = await queue.get()
                if kind == "delta":
                    pieces += 1
                    yield event("delta", text=value)
                elif kind == "error":
                    yield event("error", message=value)
                    break
                else:
                    yield event("end", elapsed=round(time.time() - started, 3), pieces=pieces)
                    break
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
