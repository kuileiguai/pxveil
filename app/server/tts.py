"""Text-to-speech adapters.

One interface, several engines, picked by id from the admin console:

  * `sapi`  - Windows SAPI, offline, instant (~20 ms a sentence)
  * `edge`  - Microsoft Edge's online voices, much better quality, needs `edge-tts`

SAPI is COM: every object belongs to the thread that made it, so one dedicated
thread owns the voice and does all the work.
"""

from __future__ import annotations

import hashlib
import os
import queue
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

try:
    import pythoncom
    import win32com.client

    HAVE_SAPI = True
except ImportError:  # not Windows, or pywin32 missing
    HAVE_SAPI = False

try:
    import edge_tts  # noqa: F401

    HAVE_EDGE = True
except ImportError:
    HAVE_EDGE = False


SAFT_22K_16BIT_MONO = 22


@dataclass
class Clip:
    path: Path
    duration: float
    sample_rate: int


def wav_duration(path: Path) -> tuple[float, int]:
    """(seconds, sample rate) of a PCM WAV, read from its chunks.

    Streaming encoders often write a placeholder data size (`0x7FFFFFFF`)
    instead of going back to patch the header. Trusting it yields absurd
    durations (44739 s for a 3 s clip), so clamp to the bytes actually on disk.
    """
    try:
        with path.open("rb") as handle:
            head = handle.read(12)
            if len(head) < 12 or head[0:4] != b"RIFF" or head[8:12] != b"WAVE":
                return 0.0, 0
            rate = channels = bits = 0
            data = 0
            while True:
                chunk = handle.read(8)
                if len(chunk) < 8:
                    break
                name = chunk[0:4]
                size = struct.unpack("<I", chunk[4:8])[0]
                if name == b"fmt ":
                    body = handle.read(size)
                    if len(body) >= 16:
                        channels, rate = struct.unpack("<HI", body[2:8])
                        bits = struct.unpack("<H", body[14:16])[0]
                elif name == b"data":
                    data = size
                    break
                else:
                    handle.seek(size + (size & 1), os.SEEK_CUR)
            if not rate or not channels or not bits:
                return 0.0, 0
            frame = channels * bits // 8
            if not frame:
                return 0.0, rate
            available = max(0, path.stat().st_size - handle.tell())
            # 占位头（或明显超出文件长度）时，以真实剩余字节为准。
            if data <= 0 or data > available:
                data = available
            return data / float(rate * frame), rate
    except OSError:
        return 0.0, 0


def list_voices() -> list[str]:
    if not HAVE_SAPI:
        return []
    pythoncom.CoInitialize()
    try:
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        return [token.GetDescription() for token in voice.GetVoices()]
    except Exception:
        return []
    finally:
        pythoncom.CoUninitialize()


def list_sapi_voices() -> list[dict[str, str]]:
    if not HAVE_SAPI:
        return []
    pythoncom.CoInitialize()
    try:
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        out = []
        for token in voice.GetVoices():
            description = token.GetDescription()
            out.append({"id": description, "name": description, "lang": ""})
        return out
    except Exception:
        return []
    finally:
        pythoncom.CoUninitialize()


async def list_edge_voices() -> list[dict[str, str]]:
    if not HAVE_EDGE:
        return []
    import edge_tts

    try:
        voices = await edge_tts.list_voices()
    except Exception:
        return []
    return [
        {
            "id": voice.get("ShortName", ""),
            "name": voice.get("FriendlyName") or voice.get("ShortName", ""),
            "lang": voice.get("Locale", ""),
        }
        for voice in voices
        if voice.get("ShortName")
    ]


class SapiTTS:
    """One voice, one output folder, cached by (voice, rate, text)."""

    def __init__(self, out_dir: Path, voice: str = "Huihui", rate: int = 0, volume: int = 100):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.want_voice = voice
        self.rate = max(-10, min(10, rate))
        self.volume = max(0, min(100, volume))
        self.voice_name = "unavailable"
        self._jobs: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        if HAVE_SAPI:
            self.voice_name = self._match_voice_name()
            self._thread = threading.Thread(target=self._serve, name="sapi", daemon=True)
            self._thread.start()

    @property
    def available(self) -> bool:
        return HAVE_SAPI and self._thread is not None

    def voices(self) -> list[str]:
        return list_voices()

    def _match_voice_name(self) -> str:
        voices = list_voices()
        if not voices:
            return "unavailable"
        wanted = self.want_voice.lower()
        chosen = next((v for v in voices if wanted in v.lower()), None)
        if chosen is None:
            chosen = next((v for v in voices if "chinese" in v.lower()), voices[0])
        return chosen

    # ---- the worker thread owns every COM object ----

    def _serve(self) -> None:
        pythoncom.CoInitialize()
        try:
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            tokens = list(speaker.GetVoices())
            by_name = {t.GetDescription(): t for t in tokens}
            fmt = win32com.client.Dispatch("SAPI.SpAudioFormat")
            fmt.Type = SAFT_22K_16BIT_MONO
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            stream.Format = fmt
        except Exception as error:
            self.voice_name = f"unavailable: {error}"
            while True:
                job = self._jobs.get()
                if job is None:
                    return
                job[2].set()

        try:
            while True:
                job = self._jobs.get()
                if job is None:
                    return
                text, target, done, voice, rate, volume = job
                try:
                    token = by_name.get(voice) if voice else None
                    if token is None and self.voice_name in by_name:
                        token = by_name[self.voice_name]
                    if token is not None:
                        speaker.Voice = token
                    speaker.Rate = self.rate if rate is None else max(-10, min(10, rate))
                    speaker.Volume = self.volume if volume is None else max(0, min(100, volume))
                    partial = target.with_suffix(".part.wav")
                    if partial.exists():
                        partial.unlink()
                    stream.Open(str(partial), 3, False)
                    try:
                        speaker.AudioOutputStream = stream
                        speaker.Speak(text, 0)
                    finally:
                        stream.Close()
                        speaker.AudioOutputStream = None
                    os.replace(partial, target)
                except Exception:
                    pass
                finally:
                    done.set()
        finally:
            try:
                speaker.AudioOutputStream = None
            except Exception:
                pass
            pythoncom.CoUninitialize()

    # ---- callers ----

    def _cache_path(
        self,
        text: str,
        voice: str | None = None,
        rate: int | None = None,
        volume: int | None = None,
    ) -> Path:
        level = self.volume if volume is None else volume
        key = f"{voice or self.voice_name}|{self.rate if rate is None else rate}|{level}|{text}".encode("utf-8")
        return self.out_dir / (hashlib.sha1(key).hexdigest()[:20] + ".wav")

    def _read(self, target: Path) -> Clip | None:
        seconds, rate = wav_duration(target)
        return Clip(target, seconds, rate) if seconds > 0 else None

    def synth(
        self,
        text: str,
        voice: str | None = None,
        rate: int | None = None,
        volume: int | None = None,
    ) -> Clip | None:
        """Writes (or reuses) the WAV for `text` and returns it. Thread-safe."""
        text = text.strip()
        if not text:
            return None
        target = self._cache_path(text, voice, rate, volume)
        if target.exists():
            clip = self._read(target)
            if clip:
                return clip
        if not self.available:
            return None
        done = threading.Event()
        self._jobs.put((text, target, done, voice, rate, volume))
        done.wait(timeout=30)
        return self._read(target)

    def prune(self, keep_seconds: float = 6 * 3600) -> int:
        """Deletes clips older than `keep_seconds`; returns how many went."""
        cutoff = time.time() - keep_seconds
        removed = 0
        for entry in self.out_dir.glob("*.wav"):
            try:
                if entry.stat().st_mtime < cutoff:
                    entry.unlink()
                    removed += 1
            except OSError:
                pass
        return removed


class Engine(Protocol):
    """What the stage service needs from a voice."""

    id: str
    label: str

    @property
    def available(self) -> bool: ...

    def voices(self) -> list[dict[str, str]]: ...

    def synth(self, text: str, voice: str | None, rate: str | None) -> Clip | None: ...


class SapiEngine:
    id = "sapi"
    label = "Windows SAPI（离线）"

    def __init__(self, out_dir: Path, rate: int = 0):
        self.tts = SapiTTS(out_dir, voice="Huihui", rate=rate)

    @property
    def available(self) -> bool:
        return self.tts.available

    def voices(self) -> list[dict[str, str]]:
        return list_sapi_voices()

    def synth(
        self,
        text: str,
        voice: str | None = None,
        rate: str | None = None,
        volume: int | None = None,
    ) -> Clip | None:
        return self.tts.synth(text, voice=voice, rate=rate, volume=volume)


class EdgeEngine:
    """Microsoft Edge online voices (edge-tts). Better quality than SAPI."""

    id = "edge"
    label = "Edge TTS（在线，需 edge-tts）"

    def __init__(self, out_dir: Path):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)

    @property
    def available(self) -> bool:
        return HAVE_EDGE

    def voices(self) -> list[dict[str, str]]:
        import asyncio

        try:
            loop = asyncio.new_event_loop()
            try:
                return loop.run_until_complete(list_edge_voices())
            finally:
                loop.close()
        except Exception:
            return []

    def synth(
        self,
        text: str,
        voice: str | None = None,
        rate: str | None = None,
        volume: str | None = None,
        pitch: str | None = None,
    ) -> Clip | None:
        text = text.strip()
        if not text or not HAVE_EDGE:
            return None
        voice = voice or "zh-CN-XiaoxiaoNeural"
        rate = rate or "+0%"
        volume = volume or "+0%"
        pitch = pitch or "+0Hz"
        key = f"edge|{voice}|{rate}|{volume}|{pitch}|{text}".encode("utf-8")
        target = self.out_dir / (hashlib.sha1(key).hexdigest()[:20] + ".mp3")
        if not (target.exists() and target.stat().st_size > 1024):
            import asyncio
            import edge_tts

            partial = target.with_suffix(".part.mp3")
            try:
                asyncio.run(
                    edge_tts.Communicate(text, voice, rate=rate, volume=volume, pitch=pitch).save(str(partial))
                )
                os.replace(partial, target)
            except Exception:
                if partial.exists():
                    partial.unlink(missing_ok=True)
                return None
        seconds = _probe_duration(target)
        return Clip(target, seconds, 24000) if seconds > 0 else None


def _probe_duration(path: Path) -> float:
    """Seconds of an MP3 through ffprobe when it is there, else a size guess."""
    import json as jsonlib
    import shutil as shutil_mod
    import subprocess

    ffprobe = shutil_mod.which("ffprobe")
    if ffprobe:
        try:
            out = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "json", str(path)],
                capture_output=True, timeout=10,
            )
            return float(jsonlib.loads(out.stdout or b"{}").get("format", {}).get("duration") or 0)
        except Exception:
            pass
    # 48 kbps mono is a fair guess for edge-tts
    try:
        return max(0.5, path.stat().st_size / 6000)
    except OSError:
        return 0.0
