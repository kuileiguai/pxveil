"""End-to-end voice test: wake word → VAD → ASR → reply, plus barge-in.

Runs against a live uvicorn instance over real WebSockets, with real speech
(Edge TTS fixtures at 16k mono), the real local VAD/KWS models and the real
Bailian ASR provider. Only the LLM is left on local rules, so the test does not
need an LLM key.

Run:  .venv/Scripts/python.exe -X utf8 tests/voice_e2e.py
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import wave

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
import websockets  # noqa: E402

from fixtures import ensure  # noqa: E402

BASE = "http://127.0.0.1:8011"
WS = "ws://127.0.0.1:8011"
FIXTURES = ensure()
SILENCE = b"\x00\x00" * 16000  # 1 s

FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}{('  ' + detail) if detail else ''}", flush=True)
    if not ok:
        FAILURES.append(label)


def pcm(name: str) -> bytes:
    with wave.open(str(FIXTURES / f"{name}.wav"), "rb") as handle:
        assert handle.getframerate() == 16000 and handle.getnchannels() == 1
        return handle.readframes(handle.getnframes())


def wav(name: str) -> bytes:
    """A whole WAV file — what a blob transport (MediaRecorder) actually sends."""
    return (FIXTURES / f"{name}.wav").read_bytes()


async def until(ws, predicate, seconds: float = 10.0) -> list[dict]:
    """Collect events until one matches, so the test waits on state not sleeps."""
    out: list[dict] = []
    deadline = asyncio.get_running_loop().time() + seconds
    while True:
        left = deadline - asyncio.get_running_loop().time()
        if left <= 0:
            return out
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=left)
        except (asyncio.TimeoutError, websockets.ConnectionClosed):
            return out
        if isinstance(raw, bytes):
            continue
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        out.append(event)
        if predicate(event):
            return out


async def feed(ws, data: bytes, chunk_bytes: int = 2048, pace: float = 0.0) -> None:
    """Send ~64 ms frames, the size the browser worklet batches."""
    for offset in range(0, len(data), chunk_bytes):
        await ws.send(data[offset : offset + chunk_bytes])
        if pace:
            await asyncio.sleep(pace)


async def drain(ws, seconds: float = 2.0) -> list[dict]:
    """Collect events until the socket goes quiet for `seconds`."""
    out: list[dict] = []
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=seconds)
        except (asyncio.TimeoutError, websockets.ConnectionClosed):
            break
        if isinstance(raw, bytes):
            continue
        try:
            out.append(json.loads(raw))
        except json.JSONDecodeError:
            pass
    return out


def states(events: list[dict]) -> list[str]:
    return [e.get("state") for e in events if e.get("type") == "voice"]


def kinds(events: list[dict]) -> list[str]:
    return [e.get("type") for e in events]


async def run() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as api:
        overview = (await api.get("/admin/api/overview")).json()
        check("local models installed",
              overview["voiceRuntime"]["wakeReady"] and overview["voiceRuntime"]["vadReady"],
              json.dumps(overview["voiceRuntime"], ensure_ascii=False))
        stage = next(s for s in overview["stages"] if s["id"] == "default")
        original_voice = json.loads(json.dumps(stage.get("voice") or {}))
        asr = stage.get("asrProviderId") or next(
            (p["id"] for p in overview["providers"] if p["kind"] == "asr"), None
        )
        if not asr:
            print("SKIP: no ASR provider configured")
            return 1

        try:
            await api.patch("/admin/api/stages/default", json={
                "asrProviderId": asr,
                "replySource": "rules",
                "voice": {
                    "enabled": True, "language": "zh", "bargeIn": True,
                    "wake": {"enabled": True, "keywords": ["你好小哈"], "threshold": 0.25,
                             "conversationSeconds": 60},
                    "vad": {"minSilenceMs": 500, "minSpeechMs": 150, "maxSpeechMs": 15000},
                },
            })
            config = (await api.get("/api/config?stage=default")).json()
            check("config exposes wake", config["voiceInput"]["wake"]["enabled"] is True,
                  json.dumps(config["voiceInput"]["wake"], ensure_ascii=False))

            # ---- 1. 语音唤醒 → 监听 → VAD 断句 → 识别 → 回答 ----
            async with websockets.connect(f"{WS}/ws?stage=default") as page, \
                       websockets.connect(f"{WS}/ws/voice?stage=default") as voice:
                await drain(page, 1.0)
                ready = json.loads(await asyncio.wait_for(voice.recv(), 5))
                check("voice socket ready", ready.get("state") == "ready",
                      json.dumps(ready, ensure_ascii=False))
                await voice.send(json.dumps({"type": "mode", "mode": "pcm"}))
                opened = await until(voice, lambda e: e.get("state") in ("standby", "off"), 20)
                check("enters standby", "standby" in states(opened), str(states(opened)))

                await feed(voice, SILENCE)
                await feed(voice, pcm("wake"))
                await feed(voice, SILENCE)
                after_wake = await drain(voice, 3.0)
                wakes = [e.get("wake") for e in after_wake if e.get("wake")]
                check("wake word spotted", bool(wakes), str(wakes))
                check("listening after wake", "listening" in states(after_wake), str(states(after_wake)))

                await feed(voice, pcm("q1"))
                await feed(voice, SILENCE)
                after_q = await until(voice, lambda e: e.get("state") == "heard" or e.get("error"), 20)
                heard = [e for e in after_q if e.get("state") == "heard"]
                check("VAD opened a segment", "capturing" in states(after_q), str(states(after_q)))
                check("ASR returned text", bool(heard),
                      json.dumps(heard, ensure_ascii=False)[:220])
                if heard:
                    print("      transcript:", heard[0].get("text"), flush=True)

                page_events = await until(page, lambda e: e.get("type") == "utterance.started", 15)
                check("page got turn_start", "turn_start" in kinds(page_events), str(kinds(page_events)))
                check("page got speech", "utterance.started" in kinds(page_events), str(kinds(page_events)))

                # ---- 2. 回答过程中抢话：打断 + 同步识别新问题 ----
                # Barge in *now*, while she is mid-sentence. The page never sends
                # `played`, so the stage stays busy exactly as during playback.
                await feed(voice, pcm("barge"))
                await feed(voice, SILENCE)
                barge = await until(voice, lambda e: e.get("state") == "heard" or e.get("error"), 20)
                sources = [e.get("bargeIn") for e in barge if e.get("bargeIn")]
                check("barge-in fired", bool(sources), str(sources))
                heard2 = [e for e in barge if e.get("state") == "heard"]
                check("new question recognised", bool(heard2),
                      json.dumps(heard2, ensure_ascii=False)[:220])
                if heard2:
                    print("      transcript:", heard2[0].get("text"), flush=True)
                page_barge = await drain(page, 4.0)
                check("page told to interrupt", "interrupted" in kinds(page_barge), str(kinds(page_barge)))
                check("new answer started", kinds(page_barge).count("turn_start") >= 1, str(kinds(page_barge)))

            # ---- 3. 按住说话（含说话中打断）----
            async with websockets.connect(f"{WS}/ws?stage=default") as page, \
                       websockets.connect(f"{WS}/ws/voice?stage=default") as voice:
                await drain(page, 1.0)
                await asyncio.wait_for(voice.recv(), 5)
                await voice.send(json.dumps({"type": "start", "mime": "audio/wav"}))
                await voice.send(wav("q2"))
                await voice.send(json.dumps({"type": "commit"}))
                events = await until(voice, lambda e: e.get("state") == "heard" or e.get("error"), 20)
                heard3 = [e for e in events if e.get("state") == "heard"]
                check("push-to-talk transcribes", bool(heard3),
                      json.dumps(heard3, ensure_ascii=False)[:220])
                if heard3:
                    print("      transcript:", heard3[0].get("text"), flush=True)
                ptt_page = await until(page, lambda e: e.get("type") == "utterance.started", 15)
                check("push-to-talk answered", "utterance.started" in kinds(ptt_page), str(kinds(ptt_page)))

                # Press again while she is talking → barge-in, then a new answer.
                await voice.send(json.dumps({"type": "barge_in"}))
                await voice.send(json.dumps({"type": "start", "mime": "audio/wav"}))
                await voice.send(wav("q1"))
                await voice.send(json.dumps({"type": "commit"}))
                events = await until(voice, lambda e: e.get("state") == "heard" or e.get("error"), 20)
                check("ptt barge-in fired", any(e.get("bargeIn") for e in events),
                      str([e.get("bargeIn") for e in events if e.get("bargeIn")]))
                heard4 = [e for e in events if e.get("state") == "heard"]
                check("ptt second question recognised", bool(heard4),
                      json.dumps(heard4, ensure_ascii=False)[:220])
                ptt_barge = await drain(page, 4.0)
                check("ptt page interrupted", "interrupted" in kinds(ptt_barge), str(kinds(ptt_barge)))

            # ---- 4. 文字输入 ----
            async with websockets.connect(f"{WS}/ws?stage=default") as page:
                await drain(page, 1.0)
                await page.send(json.dumps({"type": "ask", "text": "你是谁？"}))
                events = await drain(page, 5.0)
                check("typed question answered",
                      "turn_start" in kinds(events) and "utterance.started" in kinds(events),
                      str(kinds(events)))

                # Typing during her reply must cut her off too.
                await page.send(json.dumps({"type": "ask", "text": "现在几点了？"}))
                events = await drain(page, 5.0)
                check("typed barge-in", "interrupted" in kinds(events), str(kinds(events)))
        finally:
            await api.patch("/admin/api/stages/default", json={"voice": original_voice})

    print(flush=True)
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {FAILURES}")
        return 1
    print("all voice checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))