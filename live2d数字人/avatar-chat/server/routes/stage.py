"""Business-facing stage API: `/v1/stage/{id}/...` plus the audio file route.

This is the surface a business process drives: post an utterance, poll or wait,
cancel, interrupt, and subscribe to events. It deliberately knows nothing about
the admin console, so it can be read on its own.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from .. import text
from ..runtime import (
    AUDIO,
    UtteranceIn,
    _apply_mapping,
    get_stage,
    stage_config,
    synth,
)
from ..stage import make_utterance

router = APIRouter()

async def _prepare(stage_id: str, body: UtteranceIn) -> list[Any]:
    """One request -> one or more clips, split on sentence ends.

    A caller sending "你好。[smile]今天想聊点什么？" gets two clips with their own
    expressions, in order. Audio the caller supplied is never split.
    """
    config = stage_config(stage_id)
    if body.audioUrl:
        expression, actions = _apply_mapping(config, body.expression, body.actions)
        return [
            make_utterance(
                text.strip_tags(body.text) or body.text.strip(),
                audio_url=body.audioUrl,
                duration=body.duration or 0.0,
                expression=expression,
                actions=actions,
                cues=body.cues,
                priority=body.priority,
            )
        ]

    segments = text.split(body.text) if body.text.strip() else []
    if not segments:
        raise HTTPException(status_code=422, detail="没有可念的内容")

    out = []
    for index, segment in enumerate(segments):
        expression = body.expression or segment.expression
        actions = list(body.actions) + list(segment.actions)
        expression, actions = _apply_mapping(config, expression, actions)
        made = await synth(segment.text, config, body.voiceId) if body.synthesize else None
        out.append(
            make_utterance(
                segment.text,
                audio_url=made[0] if made else None,
                duration=made[1] if made else 0.0,
                expression=expression,
                actions=actions,
                cues=body.cues,
                # only the first may interrupt, or each clip cancels the one before
                priority=body.priority if index == 0 else "queue",
            )
        )
    return out


@router.post("/v1/stage/{stage_id}/utterances")
async def post_utterance(stage_id: str, body: UtteranceIn, request: Request):
    if not body.text.strip() and not body.audioUrl:
        raise HTTPException(status_code=422, detail="text 和 audioUrl 至少要有一个")
    stage = get_stage(stage_id)
    clips = await _prepare(stage_id, body)
    futures = []
    for clip in clips:
        stage.enqueue(clip)
        futures.append(stage.wait(clip.id))
    result: dict[str, Any] = {
        "utteranceId": clips[0].id,
        "utteranceIds": [clip.id for clip in clips],
        "status": clips[0].status,
        "clips": len(clips),
    }
    if not body.wait:
        return result
    try:
        done = await asyncio.wait_for(asyncio.gather(*futures), timeout=body.timeout)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail="等待发言结束超时") from None
    last = done[-1]
    result.update({"status": last["status"], "endedAt": last["endedAt"], "error": last.get("error")})
    return result


@router.get("/v1/stage/{stage_id}/state")
async def stage_state(stage_id: str):
    stage_config(stage_id)
    return get_stage(stage_id).state()


@router.get("/v1/stage/{stage_id}/utterances/{utterance_id}")
async def utterance_state(stage_id: str, utterance_id: str):
    stage = get_stage(stage_id)
    if stage.current and stage.current.id == utterance_id:
        return stage.current.as_dict()
    for item in list(stage.queue) + list(reversed(stage.history)):
        if item.id == utterance_id:
            return item.as_dict()
    raise HTTPException(status_code=404, detail="没有这条发言")


@router.post("/v1/stage/{stage_id}/utterances/{utterance_id}/cancel")
async def cancel_utterance(stage_id: str, utterance_id: str):
    ok = await get_stage(stage_id).cancel(utterance_id)
    if not ok:
        raise HTTPException(status_code=404, detail="没有这条发言")
    return {"ok": True}


@router.post("/v1/stage/{stage_id}/interrupt")
async def interrupt(stage_id: str):
    return {"ok": await get_stage(stage_id).interrupt()}


@router.post("/v1/stage/{stage_id}/clear")
async def clear(stage_id: str):
    return {"ok": True, "dropped": await get_stage(stage_id).clear()}


@router.post("/v1/stage/{stage_id}/say")
async def say(stage_id: str, body: UtteranceIn):
    """Convenience: text with [tags], split into sentences, each spoken."""
    config = stage_config(stage_id)
    stage = get_stage(stage_id)
    segments = text.split(body.text)
    if not segments:
        raise HTTPException(status_code=422, detail="没有可念的内容")
    ids = []
    # only the first sentence interrupts; the rest queue behind it, or each one
    # would cancel the sentence before it
    first = True
    for segment in segments:
        made = await synth(segment.text, config)
        expression, actions = _apply_mapping(config, segment.expression, segment.actions)
        utterance = make_utterance(
            segment.text,
            audio_url=made[0] if made else None,
            duration=made[1] if made else 0.0,
            expression=expression,
            actions=actions,
            priority=body.priority if first else "queue",
        )
        first = False
        stage.enqueue(utterance)
        ids.append(utterance.id)
    return {"utteranceIds": ids}


@router.get("/v1/stage/{stage_id}/events")
async def events(stage_id: str, request: Request):
    """SSE: one JSON object per line, `event:` names match the payload `type`."""
    stage_config(stage_id)

    async def stream():
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)

        async def emit(event: dict[str, Any]) -> None:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

        stage = get_stage(stage_id)
        unsubscribe = stage.subscribe(emit)
        try:
            yield "event: ready\ndata: {}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"event: {event.get('type', 'message')}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            unsubscribe()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/api/audio/{name}")
async def audio(name: str):
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=404)
    path = AUDIO / name
    if not path.is_file():
        raise HTTPException(status_code=404)
    media = "audio/mpeg" if name.endswith(".mp3") else "audio/wav"
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=86400"})
