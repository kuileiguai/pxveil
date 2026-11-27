"""The stage page: config, websockets, voice input, and one chat turn.

`/api/config` tells the page what to render. `/ws` carries play/ask/interrupt,
and `/ws/voice` turns a microphone into a question. Both sockets share the turn
state machine below: `_start_turn` / `_cancel_turn` is the single place that
decides which turn owns the mouth.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

from .. import brain, library, providers, text, vad, voice, wake, wake_probe
from ..runtime import (
    _apply_mapping,
    _speak,
    conversation,
    conversations,
    get_stage,
    hub,
    knowledge,
    life_engine,
    llm_provider,
    local_wake_ready,
    logger,
    model_record,
    public_model,
    remember,
    resolve_voice,
    rulebook,
    stage_config,
    store,
    synth,
)
from ..stage import make_utterance

router = APIRouter()

# ---------------------------------------------------------------- page api


def _life_payload(stage_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """What the page needs to run the director: config + a little live state."""
    cfg = config.get("life") or {}
    state = life_engine.state(stage_id)
    return {
        "config": cfg,
        "state": {
            "mood": state.get("mood") or {},
            "presence": state.get("presence") or {},
            "lastActivityAt": state.get("lastActivityAt"),
        },
    }


@router.get("/api/config")
async def config(stage_id: str = Query("default", alias="stage")):
    config = store.stage(stage_id)
    if config is None:
        raise HTTPException(status_code=404, detail="没有这个舞台")
    model = model_record(config.get("modelId"))
    tts_provider, voice = resolve_voice(config)
    mapping = (model or {}).get("mapping") or {}
    expr_map = mapping.get("expressions") or {}
    action_map = mapping.get("actions") or {}
    has_expressions = bool((model or {}).get("expressions"))
    # What the stage can offer as one-click actions: every non-idle motion the
    # model actually has, plus which business word (if any) maps to it.
    reverse_actions = {}
    for word, target in action_map.items():
        if target:
            reverse_actions.setdefault(str(target), word)
    # model_record() is the raw store entry; public_model() applies motionLabels.
    described = public_model(model) or {}
    motions = [
        {
            "id": item["id"],
            # An explicit label wins; otherwise fall back to the business word
            # (a model that maps nod → TapBody#2 should read "点头").
            "label": item.get("label") or item["id"],
            "group": item.get("group"),
            "index": item.get("index"),
            "idle": bool(item.get("idle")),
            "word": reverse_actions.get(item["id"]),
        }
        for item in described.get("motions") or []
        if item.get("id")
    ]
    return {
        "stage": {"id": stage_id, "name": config.get("name"), "persona": config.get("persona")},
        "character": public_model(model),
        "voice": {
            "provider": tts_provider.get("id") if tts_provider else None,
            "providerName": tts_provider.get("name") if tts_provider else None,
            "voice": (voice or {}).get("voice"),
            "rate": (voice or {}).get("rate"),
        },
        "replySource": config.get("replySource"),
        "greeting": config.get("greeting"),
        "suggestions": config.get("suggestions") or [],
        "scene": config.get("scene") or {},
        "camera": config.get("camera") or {},
        "subtitle": config.get("subtitle") or {},
        "life": _life_payload(stage_id, config),
        "knowledge": knowledge.stats(),
        # Voice input is advertised only when an ASR provider is actually usable,
        # so the page does not show a dead microphone button.
        "voiceInput": {
            "enabled": bool((config.get("voice") or {}).get("enabled"))
            and providers.usable(store.provider(config.get("asrProviderId"))),
            "language": (config.get("voice") or {}).get("language"),
            # The page picks its capture path from these: continuous PCM when
            # wake word is on, one blob per press otherwise.
            "wake": {
                "enabled": bool(((config.get("voice") or {}).get("wake") or {}).get("enabled"))
                and wake.available()
                and vad.available(),
                "keywords": ((config.get("voice") or {}).get("wake") or {}).get("keywords") or [],
                "ready": wake.available(),
                "vadReady": vad.available(),
                # Client-side wake: the browser runs the same model in WASM and
                # only uploads audio after a hit. It needs the pinyin tokens, and
                # it needs to know the assets were actually built.
                "local": local_wake_ready(),
                "expected": [
                    {"word": word, "tokens": wake.word_tokens(word)}
                    for word in (((config.get("voice") or {}).get("wake") or {}).get("keywords") or [])
                ],
                "threshold": ((config.get("voice") or {}).get("wake") or {}).get("threshold", 0.25),
                "score": ((config.get("voice") or {}).get("wake") or {}).get("score", 1.5),
            },
            "sampleRate": vad.SAMPLE_RATE,
        },
        # Only the words this model can actually perform: a LivLiv model with no
        # motion groups should not offer "点头", and a model without "sad"
        # should not offer that expression.
        "actions": [word for word in library.STANDARD_ACTIONS if action_map.get(word)],
        "motions": motions,
        "expressions": [
            word
            for word in library.STANDARD_EXPRESSIONS
            if expr_map.get(word) or (word == "neutral" and has_expressions)
        ],
    }


@router.websocket("/ws")
async def websocket(socket: WebSocket):
    await socket.accept()
    stage_id = socket.query_params.get("stage", "default")
    await hub.add(socket, stage_id)
    config = store.stage(stage_id)
    model = model_record((config or {}).get("modelId"))
    await hub.send(
        socket,
        {
            "type": "ready",
            "stageId": stage_id,
            "character": public_model(model),
            "greeting": (config or {}).get("greeting"),
        },
    )
    stage = get_stage(stage_id)
    try:
        while True:
            raw = await socket.receive_text()
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = message.get("type")
            if kind == "played":
                stage.played(message.get("utteranceId"))
            elif kind == "ask":
                _start_turn(stage_id, str(message.get("text", "")).strip())
            elif kind == "interrupt":
                # The user started speaking: stop the mouth and the generation.
                _cancel_turn(stage_id)
                await stage.clear()
                await hub.broadcast(stage_id, {"type": "interrupted", "stageId": stage_id})
            elif kind == "stop":
                _cancel_turn(stage_id)
                await stage.clear()
                await hub.send(socket, {"type": "stopped"})
            elif kind == "reset":
                _cancel_turn(stage_id)
                conversations.pop(stage_id, None)
                await stage.clear()
                await hub.broadcast(stage_id, {"type": "reset", "stageId": stage_id})
            elif kind == "ping":
                await hub.send(socket, {"type": "pong"})
            elif kind == "activity":
                # B2: a cheap heartbeat, never per mousemove. The server only
                # needs to know the user is around so an idle nudge can wait.
                await life_engine.activity(stage_id, str(message.get("kind") or "pointer"))
            elif kind == "presence":
                # B3: the page (or a sensor bridge) reports presence. The camera
                # frames never leave the browser; this is just a boolean.
                await life_engine.presence(
                    stage_id,
                    bool(message.get("present")),
                    str(message.get("source") or "camera"),
                    message.get("x"),
                )
    except WebSocketDisconnect:
        pass
    finally:
        await hub.drop(socket)


@router.websocket("/ws/wake")
async def wake_socket(socket: WebSocket):
    """唤醒自检：只有「音频进 → 解码细节出」，没有舞台、没有回合。

    舞台页的音量条是浏览器自己算的，跳动不代表音频到了服务端。这个通道把
    三段分开：帧数证明传输，峰值证明音量，拼音证明模型听成了什么。
    """
    stage_id = socket.query_params.get("stage", "default")
    await wake_probe.serve(socket, stage_config(stage_id))


@router.websocket("/ws/voice")
async def voice_socket(socket: WebSocket):
    """Microphone in, transcript out.

    Two capture paths share this socket:

      * `mode: "pcm"` — the page streams 16k mono PCM continuously. The server
        runs the wake word (A0) and VAD (A1), so "喊名字 → 说话 → 回答" needs no
        clicks, and speech during her reply barges in (A3).
      * `mode: "blob"` — push-to-talk. The page sends `start`, one recording,
        then `commit`. Works without the local models installed.

    Text frames carry control messages; binary frames are audio. Deliberately a
    separate socket from `/ws`: audio and the page's JSON chatter have different
    back-pressure and different lifetimes.
    """
    await socket.accept()
    stage_id = socket.query_params.get("stage", "default")
    config = stage_config(stage_id)
    record = store.provider(config.get("asrProviderId"))
    if not providers.usable(record):
        await socket.send_text(json.dumps({"type": "voice", "state": "idle", "error": "这个舞台还没绑定可用的识别供应商"}, ensure_ascii=False))
        await socket.close()
        return

    stage = get_stage(stage_id)
    await socket.send_text(
        json.dumps(
            {
                "type": "voice",
                "state": "ready",
                "wakeReady": wake.available(),
                "vadReady": vad.available(),
            },
            ensure_ascii=False,
        )
    )

    async def emit(event: dict[str, Any]) -> None:
        try:
            await socket.send_text(json.dumps(event, ensure_ascii=False))
        except Exception:
            pass

    async def on_question(question: str) -> None:
        _start_turn(stage_id, question)

    async def on_barge_in() -> None:
        _cancel_turn(stage_id)
        await stage.clear()
        await hub.broadcast(stage_id, {"type": "interrupted", "stageId": stage_id})

    session = voice.VoiceSession(
        stage_id=stage_id,
        config={"asrProvider": record, "voice": config.get("voice") or {}},
        emit=emit,
        history=lambda: conversation(stage_id),
        on_question=on_question,
        on_barge_in=on_barge_in,
        speaking=lambda: stage.speaking,
    )
    try:
        while True:
            message = await socket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                await session.append(message["bytes"])
                continue
            raw = message.get("text")
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = data.get("type")
            if kind == "mode":
                await session.set_mode(str(data.get("mode") or "blob"), data.get("wake"))
            elif kind == "wake":
                # The capture client detected the wake word locally.
                await session.woken(str(data.get("text") or "").strip() or "唤醒")
            elif kind == "start":
                await session.start(data.get("mime"))
            elif kind == "commit":
                await session.commit()
            elif kind == "cancel":
                await session.cancel()
            elif kind == "close":
                await session.close()
            elif kind == "barge_in":
                await session.barge_in()
            elif kind == "audio":
                # A transport that cannot send binary: base64 or data URI.
                chunk = voice.decode(data)
                if chunk:
                    await session.append(chunk)
            elif kind == "blob":
                chunk = voice.decode(data)
                if chunk:
                    await session.transcribe_blob(chunk, data.get("mime"))
            elif kind == "ping":
                await emit({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        try:
            await socket.close()
        except Exception:
            pass


# One turn in flight per stage. A new question or an interrupt cancels the old
# one, so a cancelled generation cannot keep pushing audio into the queue after
# the user has already started speaking over it.
_turn_tasks: dict[str, asyncio.Task] = {}


def _start_turn(stage_id: str, question: str) -> asyncio.Task:
    if not question:
        return asyncio.create_task(asyncio.sleep(0))
    _cancel_turn(stage_id)
    task = asyncio.create_task(_chat_turn(stage_id, question))
    _turn_tasks[stage_id] = task

    def clear(done: asyncio.Task) -> None:
        if _turn_tasks.get(stage_id) is done:
            _turn_tasks.pop(stage_id, None)
        if not done.cancelled() and done.exception():
            logger.warning("回合失败 %s: %s", stage_id, done.exception())

    task.add_done_callback(clear)
    return task


def _cancel_turn(stage_id: str) -> bool:
    task = _turn_tasks.pop(stage_id, None)
    if task is None or task.done():
        return False
    task.cancel()
    return True


async def _chat_turn(stage_id: str, question: str) -> None:
    """One question → reply → speech. Broadcast, because the asker may be the
    voice socket while the page listening is a different connection."""
    if not question:
        return
    config = stage_config(stage_id)
    stage = get_stage(stage_id)
    life_engine.observe_turn(stage_id, question)
    # A new question owns the mouth: whatever she was saying is dropped, not
    # queued behind the new answer. Same rule as `/interrupt`, so 抢话 and the
    # stop button behave identically no matter which of the three inputs fired.
    if stage.speaking or stage.queue:
        await stage.clear()
        await hub.broadcast(stage_id, {"type": "interrupted", "stageId": stage_id, "reason": "new_question"})
    await hub.broadcast(stage_id, {"type": "turn_start", "question": question})
    history = list(conversation(stage_id))
    remember(stage_id, "user", question)

    # A rule fires before the model: it is how an operator hard-wires a greeting,
    # a pitch, or a refusal without touching code.
    hit = rulebook.match(question) if config.get("rulesEnabled", True) else None
    if hit is not None:
        await hub.broadcast(stage_id, {"type": "reply", "text": hit.reply, "source": "rule", "rule": hit.name})
        expression, actions = _apply_mapping(config, hit.expression, hit.actions)
        for segment in text.split(hit.reply):
            made = await synth(segment.text, config)
            stage.enqueue(
                make_utterance(
                    segment.text,
                    audio_url=made[0] if made else None,
                    duration=made[1] if made else 0.0,
                    expression=expression if segment.expression is None else None,
                    actions=list(actions) + list(segment.actions),
                    source="rule",
                )
            )
        remember(stage_id, "assistant", text.strip_tags(hit.reply))
        await hub.broadcast(stage_id, {"type": "turn_end"})
        return

    if config.get("replySource") != "llm":
        # The local rule engine is instant, so there is nothing to stream.
        try:
            answer = await asyncio.to_thread(
                brain.reply, question, history, config.get("replySource"), config.get("persona")
            )
        except Exception as error:
            await hub.broadcast(stage_id, {"type": "error", "message": f"回复生成失败：{error}"})
            return
        await hub.broadcast(stage_id, {"type": "reply", "text": answer.text, "source": answer.source})
        await _speak(stage_id, stage, config, answer.text)
        remember(stage_id, "assistant", text.strip_tags(answer.text))
        await hub.broadcast(stage_id, {"type": "turn_end"})
        return

    # Streaming path: speak each sentence as soon as it is complete instead of
    # waiting for the whole answer.
    spoken: list[str] = []
    pending = ""
    source = "llm"
    # Retrieval happens once per turn and rides along in the system prompt, so
    # the model answers from the operator's documents instead of guessing.
    context = knowledge.context(question) if config.get("knowledgeEnabled", True) else ""
    enriched = question
    mood_line = life_engine.mood_line(stage_id)
    if mood_line:
        enriched = f"{question}\n\n{mood_line}"
    if context:
        enriched = (
            f"{question}\n\n"
            "以下是资料，回答时优先使用；资料里没有的就直说不知道，不要编：\n"
            f"{context}"
        )
        await hub.broadcast(stage_id, {"type": "knowledge", "hits": knowledge.search(question)})
    try:
        stream = brain.stream_reply(enriched, history, config.get("persona"), llm_provider(config))
        # urllib's response iterator blocks; pull it on a worker thread so the
        # event loop keeps serving the stage while the model is generating.
        sentinel = object()

        def pull():
            return next(stream, sentinel)

        while True:
            piece = await asyncio.to_thread(pull)
            if piece is sentinel:
                break
            pending += piece
            await hub.broadcast(stage_id, {"type": "reply_delta", "text": piece})
            ready, pending = _take_sentences(pending)
            for sentence in ready:
                spoken.append(sentence)
                await _speak(stage_id, stage, config, sentence)
        ready, pending = _take_sentences(pending, flush=True)
        for sentence in ready:
            spoken.append(sentence)
            await _speak(stage_id, stage, config, sentence)
    except asyncio.CancelledError:
        # A new question or an interrupt stopped this turn. Whatever was already
        # spoken stays in history; the rest is dropped rather than queued.
        if spoken:
            remember(stage_id, "assistant", text.strip_tags("".join(spoken)))
        raise
    except Exception as error:
        await hub.broadcast(stage_id, {"type": "error", "message": f"回复生成失败：{error}"})
        await hub.broadcast(stage_id, {"type": "turn_end"})
        return

    full = "".join(spoken)
    if full:
        await hub.broadcast(stage_id, {"type": "reply", "text": full, "source": source})
        remember(stage_id, "assistant", text.strip_tags(full))
    await hub.broadcast(stage_id, {"type": "turn_end"})


_SENTENCE_END = "。！？!?；;\n"


def _take_sentences(buffer: str, flush: bool = False) -> tuple[list[str], str]:
    """Split off complete sentences so streaming can start speaking early.

    Short fragments stay buffered: speaking "嗯" alone sounds broken, so a
    sentence is only released once it is long enough or the stream has ended.
    """
    out: list[str] = []
    rest = buffer
    while True:
        cut = -1
        depth = 0
        for index, char in enumerate(rest):
            if char in "「『“‘(":
                depth += 1
            elif char in "」』”’)" and depth > 0:
                depth -= 1
            elif char in _SENTENCE_END and depth == 0:
                cut = index
                break
        if cut < 0:
            break
        candidate = rest[: cut + 1]
        if len(candidate.strip()) < 4 and not flush:
            # too short to speak on its own; keep collecting
            remainder = rest[cut + 1 :]
            nxt = -1
            for index, char in enumerate(remainder):
                if char in _SENTENCE_END:
                    nxt = index
                    break
            if nxt < 0:
                break
            candidate = rest[: cut + 1 + nxt + 1]
            rest = rest[cut + 1 + nxt + 1 :]
        else:
            rest = rest[cut + 1 :]
        if candidate.strip():
            out.append(candidate.strip())
    if flush and rest.strip():
        out.append(rest.strip())
        rest = ""
    return out, rest
