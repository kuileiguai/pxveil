"""唤醒自检：把「麦克风 → 服务端 → 唤醒模型」三段分开测。

唤醒判定只由 sherpa-onnx 的 KWS 完成，这里不碰 ASR。舞台页的音量条是
**浏览器自己算的**，它跳动只能证明麦克风有声音，不能证明音频送到了服务端，
更不能证明唤醒模型听成了什么。这个页面把三段拆开：

  1. 浏览器音量条        —— 麦克风有没有声音（纯前端）
  2. 服务端收到的帧数     —— 音频有没有真的传过去
  3. 唤醒模型听到的拼音   —— 模型把你说的话听成了什么

第 3 段有个坑：KWS 只在**命中那一步**才给出 token，没命中时永远空白，所以
「拼音栏是空的」并不等于「没听到」。页面同时显示模型期望的拼音，照着读即可。
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from . import vad, wake

SAMPLE_RATE = vad.SAMPLE_RATE


class WakeTester:
    """One wake-test stream. Deliberately separate from VoiceSession.

    The stage's session does many things; when wake detection misbehaves we want
    a place with no state machine in the way — just audio in, decoder output out.
    """

    def __init__(self, emit, keywords: list[str], threshold: float, score: float):
        self.emit = emit
        self.keywords = keywords
        self.threshold = threshold
        self.score = score
        self.spotter = wake.Spotter(keywords=keywords, threshold=threshold, score=score)
        self.frames = 0
        self.samples = 0
        self.peak = 0.0
        self.peak_all = 0.0
        self.hits: list[dict[str, Any]] = []
        self.tokens: list[str] = []
        self.last_tokens: list[str] = []
        self.silent_since = 0.0
        self._voice_seen = False
        self._tick = 0.0
        # Each loud→quiet stretch counts as one attempt. Without this a miss
        # is indistinguishable from "you never spoke", which is the one thing
        # this page exists to tell apart.
        self.attempts = 0

    @property
    def ready(self) -> bool:
        return self.spotter.ready

    async def feed(self, pcm: bytes) -> None:
        import numpy as np

        if len(pcm) % 2:
            pcm = pcm[:-1]
        if not pcm:
            return
        samples = np.frombuffer(pcm, dtype=np.int16)
        peak = float(np.max(np.abs(samples))) / 32768.0 if samples.size else 0.0
        self.frames += 1
        self.samples += samples.size
        self.peak = peak
        if peak > self.peak_all:
            self.peak_all = peak
        now = time.monotonic()

        hit, tokens = self.spotter.accept_detail(pcm)
        if tokens:
            # Keep the last non-empty decode. The model exposes tokens only on
            # the step that fires, so this is the phrase it matched.
            self.last_tokens = tokens
        if not hit and peak < 0.02:
            # Quiet after sound: close the phrase, exactly as the live session
            # does. Without this the tester would under-report the same way.
            if self._voice_seen:
                self._voice_seen = False
                self.attempts += 1
                hit, extra = self.spotter.flush_detail()
                if extra:
                    self.last_tokens = extra
                if not hit:
                    await self.emit(
                        {
                            "type": "wake",
                            "event": "miss",
                            "attempts": self.attempts,
                            "hits": len(self.hits),
                        }
                    )
        elif peak >= 0.02:
            self._voice_seen = True
        if tokens and tokens != self.tokens:
            self.tokens = tokens
            # Pinyin as the model heard it. This is the single most useful
            # signal: it proves audio arrived AND shows how it was interpreted.
            await self.emit(
                {
                    "type": "wake",
                    "event": "tokens",
                    "tokens": tokens,
                    "pinyin": " ".join(tokens),
                }
            )
        if hit:
            self.hits.append({"text": hit, "at": round(time.monotonic(), 3)})
            self.tokens = []
            await self.emit(
                {
                    "type": "wake",
                    "event": "hit",
                    "text": hit,
                    "count": len(self.hits),
                    "attempts": self.attempts,
                    "pinyin": " ".join(self.last_tokens),
                }
            )

        if now - self._tick > 0.12:
            self._tick = now
            await self.emit(
                {
                    "type": "wake",
                    "event": "meter",
                    "level": round(peak, 3),
                    "peak": round(self.peak_all, 3),
                    "frames": self.frames,
                    "seconds": round(self.samples / SAMPLE_RATE, 1),
                    "hits": len(self.hits),
                    "attempts": self.attempts,
                }
            )

    async def snapshot(self) -> dict[str, Any]:
        return {
            "type": "wake",
            "event": "snapshot",
            "ready": self.ready,
            "error": self.spotter.error,
            "keywords": self.keywords,
            "threshold": self.threshold,
            "score": self.score,
            "frames": self.frames,
            "seconds": round(self.samples / SAMPLE_RATE, 1),
            "peak": round(self.peak_all, 3),
            "hits": self.hits,
            "attempts": self.attempts,
            "tokens": self.tokens,
            "lastTokens": self.last_tokens,
        }

    def reset(self) -> None:
        self.spotter.reset()
        self.tokens = []
        self.frames = 0
        self.samples = 0
        self.peak_all = 0.0
        self.hits = []
        self.attempts = 0
        self._voice_seen = False


async def serve(socket: WebSocket, config: dict[str, Any]) -> None:
    """`/ws/wake` — audio in, decoder detail out. No stage, no turns."""
    await socket.accept()

    async def emit(event: dict[str, Any]) -> None:
        try:
            await socket.send_text(json.dumps(event, ensure_ascii=False))
        except Exception:
            pass

    voice = config.get("voice") or {}
    wake_cfg = voice.get("wake") or {}
    keywords = [str(w).strip() for w in (wake_cfg.get("keywords") or wake.DEFAULT_KEYWORDS) if str(w).strip()]
    keywords = keywords or list(wake.DEFAULT_KEYWORDS)
    tester = WakeTester(
        emit,
        keywords=keywords,
        threshold=float(wake_cfg.get("threshold") or 0.25),
        score=float(wake_cfg.get("score") or 1.5),
    )

    await emit(
        {
            "type": "wake",
            "event": "ready",
            "ready": tester.ready,
            "error": tester.spotter.error,
            "keywords": keywords,
            # What the KWS model actually matches: initial/final pinyin tokens.
            # Showing it turns "喊了没反应" into "照着这个读".
            "expected": [{"word": word, "tokens": wake.word_tokens(word)} for word in keywords],
            "threshold": tester.threshold,
            "score": tester.score,
            "vadReady": vad.available(),
        }
    )

    try:
        while True:
            message = await socket.receive()
            if message.get("type") == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                await tester.feed(message["bytes"])
                continue
            raw = message.get("text")
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = data.get("type")
            if kind == "reset":
                tester.reset()
                await emit({"type": "wake", "event": "reset"})
            elif kind == "ping":
                await emit({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        try:
            await socket.close()
        except Exception:
            pass