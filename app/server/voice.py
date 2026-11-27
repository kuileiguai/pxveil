"""语音输入会话：三种交互方式共用的状态机。

Roadmap A 组落地。三条入口，一条出口：

    唤醒词(A0) ─┐
    按住说话   ─┼─► 一段 PCM ─► ASR(A4) ─► 一个问题 ─► 现有对话回合
    文字输入   ─┘（文字直接进回合，不走这里）

状态：

    off ──开麦──► standby ──唤醒词──► listening ──VAD开口──► capturing
                    ▲                    │  ▲                  │
                    │                    │  └──识别完，继续听──┘
                    └──静默超时───────────┘

常听件（VAD/A0）全部本地跑，符合 ROADMAP「常听本地、识别可配」：只有切出来的
那一段音频才上云做 ASR。浏览器只采集 16k 单声道 PCM，断句和唤醒都在服务端，
所以将来换成原生采集进程（桌宠壳 / 终端麦克风阵列）时这套逻辑不用重写。

打断（A3）：她正在说话时检测到用户开口，立刻停嘴 + 取消正在生成的回合，
但**继续录用户这一段**——打断和提问是同一个动作，不是两个。
"""

from __future__ import annotations

import asyncio
import base64
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from . import audio, providers, vad, wake
from .providers.base import ProviderError

Emit = Callable[[dict[str, Any]], Awaitable[None]]

OFF = "off"
STANDBY = "standby"      # mic open, waiting for the wake word
LISTENING = "listening"  # woken, waiting for the user to speak
CAPTURING = "capturing"  # the user is speaking right now
TRANSCRIBING = "transcribing"

# How long after a reply we keep listening without needing the wake word again.
DEFAULT_CONVERSATION_SECONDS = 20.0
# Sustained speech required before cutting her off. Browser AEC removes most of
# her own voice; this stops a cough or a residual echo from doing it.
BARGE_IN_MS = 260
# Below this peak the frame counts as quiet. Used only to decide when a wake
# phrase has ended, so it is deliberately low — room tone sits around 0.005.
QUIET_LEVEL = 0.02
# How long after the user goes quiet we close an unfinished wake phrase.
FLUSH_AFTER = 0.25


def _peak(pcm: bytes) -> float:
    import numpy as np

    samples = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype=np.int16)
    if not samples.size:
        return 0.0
    return float(np.max(np.abs(samples))) / 32768.0


@dataclass
class VoiceSession:
    """One microphone stream for one stage."""

    stage_id: str
    config: dict[str, Any]
    emit: Emit
    history: Callable[[], list[dict[str, str]]]
    on_question: Callable[[str], Awaitable[None]]
    on_barge_in: Callable[[], Awaitable[None]]
    speaking: Callable[[], bool]

    state: str = OFF
    mode: str = "ptt"
    # Where wake detection runs. "server" = this session runs the KWS (桌宠壳 /
    # 终端采集端 / 浏览器降级); "client" = the capture client detects it and sends
    # a `wake` event, so standby audio never has to be uploaded at all.
    wake_by: str = "server"
    # A press owns its own buffer even on a continuous socket, so push-to-talk
    # works while 常听 is running without the VAD stealing the audio.
    pressing: bool = False
    # Push-to-talk buffers raw PCM; wake mode uses the VAD segmenter instead.
    buffer: bytearray = field(default_factory=bytearray)
    mime: str = "audio/wav"
    busy: bool = False
    segmenter: vad.Segmenter | None = None
    spotter: wake.Spotter | None = None
    _last_activity: float = 0.0
    _interrupted: bool = False
    _level_tick: float = 0.0
    _level: float = 0.0
    # Standby-only: tracks "was there sound, and has it stopped" so the wake
    # phrase is closed exactly once per utterance.
    _voice_seen: bool = False
    _quiet_since: float = 0.0

    # ---- lifecycle ----

    @property
    def voice_cfg(self) -> dict[str, Any]:
        return self.config.get("voice") or {}

    @property
    def wake_cfg(self) -> dict[str, Any]:
        return self.voice_cfg.get("wake") or {}

    @property
    def wake_enabled(self) -> bool:
        return bool(self.wake_cfg.get("enabled"))

    async def open(self) -> None:
        """The mic went live. Wake mode arms the spotter; PTT just waits."""
        self.buffer = bytearray()
        self._interrupted = False
        # Loading the ONNX models takes a second or two. Off the event loop, or
        # the whole stage (audio, other pages) stalls while the mic opens.
        # A client that detects the wake word itself needs no server spotter.
        if self.wake_enabled and self.wake_by == "server" and self.spotter is None:
            self.spotter = await asyncio.to_thread(self._build_wake)
        if self.segmenter is None:
            self.segmenter = await asyncio.to_thread(self._build_vad)
        if self.wake_enabled and self.wake_by == "client":
            await self._enter(STANDBY)
        elif self.wake_enabled and self.spotter is not None and self.spotter.ready:
            await self._enter(STANDBY)
        elif self.wake_enabled:
            reason = (self.spotter.error if self.spotter else "") or "唤醒模型没装"
            await self.emit({"type": "voice", "state": OFF, "error": f"唤醒不可用：{reason}（按住说话仍可用）"})
            await self._enter(LISTENING, wake=False)
        else:
            await self._enter(OFF)

    def _build_vad(self) -> vad.Segmenter:
        cfg = self.voice_cfg.get("vad") or {}
        return vad.Segmenter(
            threshold=float(cfg.get("threshold") or 0.5),
            min_speech_ms=int(cfg.get("minSpeechMs") or 200),
            min_silence_ms=int(cfg.get("minSilenceMs") or 600),
            max_speech_ms=int(cfg.get("maxSpeechMs") or 15000),
        )

    def _build_wake(self) -> wake.Spotter:
        cfg = self.wake_cfg
        words = [str(w).strip() for w in (cfg.get("keywords") or wake.DEFAULT_KEYWORDS) if str(w).strip()]
        return wake.Spotter(
            keywords=words or list(wake.DEFAULT_KEYWORDS),
            threshold=float(cfg.get("threshold") or 0.25),
            score=float(cfg.get("score") or 1.5),
        )

    async def close(self) -> None:
        self.buffer = bytearray()
        self.pressing = False
        if self.segmenter is not None:
            self.segmenter.reset()
        await self._enter(OFF)

    async def _enter(self, state: str, **extra: Any) -> None:
        self.state = state
        self._last_activity = time.monotonic()
        await self.emit({"type": "voice", "state": state, **extra})

    # ---- push-to-talk ----

    async def start(self, mime: str | None = None) -> None:
        """Button pressed. Cut her off first, then record."""
        self.buffer = bytearray()
        self.pressing = True
        self.mime = mime or "audio/wav"
        if self.segmenter is not None:
            self.segmenter.reset()
        await self._barge_in("ptt")
        await self._enter(CAPTURING, source="ptt")

    async def append(self, chunk: bytes) -> None:
        """Raw PCM from the page, or a whole blob from a simpler transport."""
        if self.pressing:
            self.buffer.extend(chunk)
        elif self.mode == "pcm":
            await self._feed_pcm(chunk)
        else:
            self.buffer.extend(chunk)

    async def commit(self) -> None:
        """Button released (or a blob arrived): transcribe and ask."""
        if self.busy:
            return
        if self.pressing or self.mode != "pcm":
            self.pressing = False
            if not self.buffer:
                await self._resume()
                return
            data = bytes(self.buffer)
            self.buffer = bytearray()
            await self._transcribe(data, mime=self.mime)
            return
        segment = self.segmenter.flush() if self.segmenter else None
        if segment is not None:
            await self._transcribe(segment.pcm)
        else:
            await self._resume()

    async def cancel(self) -> None:
        self.buffer = bytearray()
        self.pressing = False
        if self.segmenter is not None:
            self.segmenter.reset()
        await self._resume()

    # ---- continuous PCM (wake word + VAD) ----

    async def set_mode(self, mode: str, wake_by: str | None = None) -> None:
        """`pcm` = continuous 16k mono frames; `blob` = one shot per press.

        `wake_by="client"` means the capture side runs the wake word locally and
        will send `wake`; this session then skips its own KWS.
        """
        self.mode = mode
        if wake_by in ("server", "client"):
            self.wake_by = wake_by
        if mode == "pcm":
            await self.open()

    async def woken(self, text: str) -> None:
        """The capture client spotted the wake word itself.

        Same transition the server-side spotter makes, so both paths behave
        identically from here on: cut her off, open the conversation, and let
        the VAD take the question.
        """
        if not self.wake_enabled:
            return
        self._voice_seen = False
        self._quiet_since = 0.0
        await self._barge_in("wake")
        if self.segmenter is not None:
            self.segmenter.reset()
        self.state = LISTENING
        self._last_activity = time.monotonic()
        await self.emit({"type": "voice", "state": LISTENING, "wake": text, "by": "client"})

    async def _feed_pcm(self, pcm: bytes) -> None:
        if self.segmenter is None:
            self.segmenter = await asyncio.to_thread(self._build_vad)
        now = time.monotonic()

        # A live level in every state, standby included. Without it "喊了没反应"
        # is unanswerable: you cannot tell a dead microphone from a missed
        # keyword. The page draws this as the mic meter.
        await self._emit_level(pcm, now)

        # The wake word only matters while we are not already in a conversation,
        # and only when this session owns the detection.
        if self.state == STANDBY and self.wake_by == "server" and self.spotter is not None:
            hit = self.spotter.accept(pcm)
            loud = _peak(pcm) > QUIET_LEVEL
            if loud:
                self._voice_seen = True
                self._quiet_since = 0.0
            elif self._voice_seen and not self._quiet_since:
                self._quiet_since = now
            if not hit and self._voice_seen and self._quiet_since and now - self._quiet_since >= FLUSH_AFTER:
                # The user stopped talking. Close the phrase: the decoder only
                # reports a match once it sees frames past the last syllable,
                # so stopping dead on the final word would otherwise never
                # trigger. Once per quiet stretch, not once per frame.
                self._voice_seen = False
                self._quiet_since = 0.0
                hit = self.spotter.flush()
            if hit:
                self._voice_seen = False
                self._quiet_since = 0.0
                await self._barge_in("wake")
                await self.emit({"type": "voice", "state": LISTENING, "wake": hit})
                self.state = LISTENING
                self._last_activity = now
                if self.segmenter is not None:
                    self.segmenter.reset()
                return

        if self.state not in (LISTENING, CAPTURING):
            return
        if self.busy:
            # A recognition is in flight. Drop this audio rather than queueing
            # a second question the user did not finish asking.
            return

        events = self.segmenter.accept(pcm) if self.segmenter else []
        for event in events:
            if event["kind"] == "start":
                self._interrupted = False
                self.state = CAPTURING
                await self.emit({"type": "voice", "state": CAPTURING, "source": "vad"})
                continue
            # She should stop the moment the user starts, not when the sentence
            # ends. Checked before the segment closes so a short utterance that
            # arrives in one burst still cuts her off.
            await self._maybe_barge_in(event["segment"].speech_ms)
            await self._transcribe(event["segment"].pcm, forced=event["segment"].forced)

        # Still speaking: cut her off once enough speech has accumulated.
        # Measured in audio, not wall clock, so it behaves the same whether the
        # transport paces frames or delivers them in a burst.
        if self.segmenter is not None and self.segmenter.in_speech:
            await self._maybe_barge_in(self.segmenter.speech_ms)

        await self._check_timeout(now)

    async def _emit_level(self, pcm: bytes, now: float) -> None:
        """Peak level of the last frame, ~10 times a second.

        Computed from the raw PCM rather than the VAD, because the VAD is only
        fed while a conversation is open — and the state that most needs a meter
        is standby, before anything has matched.
        """
        if now - self._level_tick < 0.1:
            return
        self._level_tick = now
        import numpy as np

        samples = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype=np.int16)
        if not samples.size:
            return
        peak = float(np.max(np.abs(samples))) / 32768.0
        # Ease up fast, fall slowly: a meter that snaps back to zero between
        # syllables reads as flicker, not as sound.
        self._level = max(peak, self._level * 0.7)
        await self.emit({"type": "voice", "state": self.state, "level": round(self._level, 3)})

    async def _maybe_barge_in(self, speech_ms: int) -> None:
        if self._interrupted or speech_ms < BARGE_IN_MS:
            return
        if not self.speaking() or self.voice_cfg.get("bargeIn") is False:
            return
        self._interrupted = True
        await self._barge_in("vad")

    async def _check_timeout(self, now: float) -> None:
        if not self.wake_enabled or self.state != LISTENING:
            return
        window = float(self.wake_cfg.get("conversationSeconds") or DEFAULT_CONVERSATION_SECONDS)
        if window > 0 and now - self._last_activity > window:
            if self.segmenter is not None:
                self.segmenter.reset()
            await self._enter(STANDBY, reason="timeout")

    async def _barge_in(self, source: str) -> None:
        if not self.speaking():
            return
        if self.voice_cfg.get("bargeIn") is False:
            return
        await self.on_barge_in()
        await self.emit({"type": "voice", "state": self.state, "bargeIn": source})

    async def barge_in(self) -> None:
        """Explicit barge-in from a transport that detects speech itself."""
        await self._barge_in("client")

    # ---- recognition ----

    async def _transcribe(self, pcm: bytes, mime: str | None = None, forced: bool = False) -> None:
        if self.busy or not pcm:
            return
        self.busy = True
        try:
            await self._enter(TRANSCRIBING)
            record = self.config.get("asrProvider")
            if record is None:
                await self.emit({"type": "voice", "state": OFF, "error": "这个舞台还没绑定识别供应商"})
                return
            # Continuous mode already carries 16k mono PCM; wrap it rather than
            # transcoding. A blob transport keeps whatever container it sent.
            if mime is None:
                pcm = audio.wav_from_pcm(pcm, vad.SAMPLE_RATE)
                mime = "audio/wav"
            cfg = self.voice_cfg
            turns = int(cfg.get("contextTurns") or 0)
            try:
                result = await asyncio.to_thread(
                    providers.transcribe,
                    record,
                    pcm,
                    mime,
                    language=cfg.get("language"),
                    hotwords=cfg.get("hotwords") or [],
                    context=self.history()[-2 * turns:] if turns else [],
                )
            except ProviderError as error:
                await self.emit({"type": "voice", "state": self.state, "error": str(error)})
                await self._resume()
                return
            text_value = (result.text or "").strip()
            if not text_value:
                await self.emit({"type": "voice", "state": self.state, "error": "没听清"})
                await self._resume()
                return
            await self.emit(
                {
                    "type": "voice",
                    "state": "heard",
                    "text": text_value,
                    "language": result.language,
                    "duration": result.duration,
                    "provider": result.provider,
                    "forced": forced,
                }
            )
            await self.on_question(text_value)
            await self._resume()
        finally:
            self.busy = False

    async def _resume(self) -> None:
        """After a turn, keep the conversation open or go back to sleep."""
        if self.segmenter is not None:
            self.segmenter.reset()
        if self.mode != "pcm":
            await self._enter(OFF)
        elif self.wake_enabled:
            await self._enter(LISTENING)
        else:
            await self._enter(OFF)

    # ---- one-shot blob transport ----

    async def transcribe_blob(self, data: bytes, mime: str | None = None) -> dict[str, Any]:
        self.buffer = bytearray(data)
        self.mime = mime or self.mime
        self.pressing = True
        await self.commit()
        return {"ok": True}


def decode(message: dict[str, Any]) -> bytes | None:
    """Accept base64 or a data URI from a transport that cannot send binary."""
    raw = message.get("audio") or message.get("data")
    if not isinstance(raw, str) or not raw:
        return None
    if raw.startswith("data:"):
        _, _, raw = raw.partition(",")
    try:
        return base64.b64decode(raw)
    except Exception:
        return None


__all__ = ["VoiceSession", "decode", "OFF", "STANDBY", "LISTENING", "CAPTURING", "TRANSCRIBING"]