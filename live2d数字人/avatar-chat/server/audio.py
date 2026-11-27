"""Audio helpers for the voice path.

ASR providers want a specific container: 百炼 accepts wav / mp3 / opus, an
OpenAI-compatible endpoint accepts webm/m4a too. The browser can produce any of
those depending on how the page records, so this module normalises what comes
in before it reaches a provider.

`ffmpeg` is used when a transcode is unavoidable (webm from MediaRecorder). It is
optional: when it is missing and the input is already acceptable, nothing is
converted, and the caller gets a clear error otherwise.
"""

from __future__ import annotations

import shutil
import struct
import subprocess

WAV_MIMES = {"audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"}
PASSTHROUGH = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/opus": "opus",
    "audio/ogg": "opus",
    "audio/webm": "webm",
    "audio/mp4": "m4a",
    "audio/x-m4a": "m4a",
}
# Formats 百炼 Qwen ASR accepts as-is.
BAILIAN_FORMATS = {"wav", "mp3", "opus"}


def format_for(mime: str | None, name: str = "") -> str | None:
    """Best guess at a container name from a MIME type or a filename."""
    mime = (mime or "").split(";")[0].strip().lower()
    if mime in WAV_MIMES:
        return "wav"
    if mime in PASSTHROUGH:
        return PASSTHROUGH[mime]
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return {"wav": "wav", "mp3": "mp3", "opus": "opus", "ogg": "opus", "webm": "webm", "m4a": "m4a"}.get(suffix)


def wav_info(data: bytes) -> tuple[int, int, int]:
    """(sample rate, channels, bits) of a PCM WAV, or (0, 0, 0)."""
    if len(data) < 44 or data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        return 0, 0, 0
    offset = 12
    rate = channels = bits = 0
    while offset + 8 <= len(data):
        name = data[offset : offset + 4]
        size = struct.unpack("<I", data[offset + 4 : offset + 8])[0]
        if name == b"fmt " and offset + 24 <= len(data):
            body = data[offset + 8 : offset + 24]
            channels = struct.unpack("<H", body[2:4])[0]
            rate = struct.unpack("<I", body[4:8])[0]
            bits = struct.unpack("<H", body[14:16])[0]
        elif name == b"data":
            break
        offset += 8 + size + (size & 1)
    return rate, channels, bits


def wav_from_pcm(pcm: bytes, rate: int = 16000, channels: int = 1, bits: int = 16) -> bytes:
    """Wraps raw little-endian PCM in a canonical 44-byte WAV header."""
    block = channels * bits // 8
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,  # PCM
        channels,
        rate,
        rate * block,
        block,
        bits,
        b"data",
        len(pcm),
    )
    return header + pcm


def _ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def transcode(data: bytes, target_rate: int = 16000) -> bytes:
    """Decode anything ffmpeg understands into 16 kHz mono WAV."""
    ffmpeg = _ffmpeg()
    if not ffmpeg:
        raise RuntimeError("需要 ffmpeg 才能转换这段音频（webm/m4a → wav）")
    result = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
         "-ac", "1", "-ar", str(target_rate), "-f", "wav", "pipe:1"],
        input=data,
        capture_output=True,
        timeout=60,
    )
    if result.returncode != 0 or not result.stdout:
        message = result.stderr.decode("utf-8", "ignore").strip() or "ffmpeg 转换失败"
        raise RuntimeError(message)
    return result.stdout


def prepare(data: bytes, mime: str | None, name: str = "", rate: int = 16000) -> tuple[bytes, str, int]:
    """(payload, format, sample_rate) ready to hand to an ASR provider.

    `sample_rate` is 0 when it cannot be known (mp3/opus without a probe); the
    provider omits it and lets the service infer.
    """
    if not data:
        raise ValueError("没有音频数据")
    fmt = format_for(mime, name)
    if fmt == "wav":
        found, _, _ = wav_info(data)
        if found:
            return data, "wav", found
        # A WAV MIME with a body that is not RIFF is not worth guessing at.
        raise ValueError("这段数据不是有效的 WAV")
    if fmt in {"mp3", "opus"}:
        return data, fmt, 0
    converted = transcode(data, rate)
    found, _, _ = wav_info(converted)
    return converted, "wav", found or rate


def mime_for(fmt: str) -> str:
    return {"wav": "audio/wav", "mp3": "audio/mpeg", "opus": "audio/opus"}.get(fmt, "application/octet-stream")
