"""OpenAI-compatible /audio/transcriptions.

The lowest common denominator of hosted ASR: OpenAI itself, whisper.cpp's
server, FunASR gateways, and most Chinese relays speak it. One multipart POST,
one JSON body back:

    POST {baseUrl}/audio/transcriptions
    file=<binary>, model=whisper-1, language=zh, prompt=<hotwords>

Hotwords ride in the `prompt` field — that is the only hint the spec offers, and
Whisper-family models use it as a vocabulary prior. `response_format=json`
keeps the reply to `{"text": "..."}`; `verbose_json` would add duration and
language, but not every compatible server implements it, so this adapter asks
for the simple shape and tolerates the verbose one.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from typing import Any

from ... import audio
from ..base import AsrResult, ProviderError


def available(record: dict[str, Any]) -> bool:
    return bool(record.get("baseUrl"))


def _endpoint(record: dict[str, Any]) -> str:
    base = str(record.get("baseUrl") or "").strip().rstrip("/")
    if not base:
        raise ProviderError("还没填 Base URL")
    if base.endswith("/audio/transcriptions"):
        return base
    return base + "/audio/transcriptions"


def _multipart(fields: dict[str, str], filename: str, payload: bytes, mime: str) -> tuple[bytes, str]:
    boundary = "----avatar" + uuid.uuid4().hex
    chunks: list[bytes] = []
    for name, value in fields.items():
        if value is None or value == "":
            continue
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    chunks.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(payload)
    chunks.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def transcribe(
    record: dict[str, Any],
    audio_bytes: bytes,
    mime: str | None,
    *,
    language: str | None = None,
    hotwords: list[str] | None = None,
    context: list[dict[str, str]] | None = None,
    name: str = "",
) -> AsrResult:
    try:
        payload, fmt, _ = audio.prepare(audio_bytes, mime, name)
    except (ValueError, RuntimeError) as error:
        raise ProviderError(f"音频读不出来：{error}") from None
    suffix = {"wav": "wav", "mp3": "mp3", "opus": "opus", "webm": "webm", "m4a": "m4a"}.get(fmt or "", "wav")
    # Whisper's `prompt` is a free-text prior, not a list. Join the hotwords the
    # way a person would say them so the model sees them as natural words.
    prompt = "、".join(str(item).strip() for item in (hotwords or []) if str(item).strip())[:800]
    fields = {
        "model": record.get("model") or "whisper-1",
        "language": language or "",
        "prompt": prompt,
        "response_format": "json",
        "temperature": "0",
    }
    body, content_type = _multipart(fields, f"speech.{suffix}", payload, audio.mime_for(fmt or "wav"))
    headers = {"Content-Type": content_type}
    if record.get("apiKey"):
        headers["Authorization"] = f"Bearer {record['apiKey']}"
    request = urllib.request.Request(_endpoint(record), data=body, method="POST", headers=headers)
    timeout = float(record.get("timeout") or 60)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "ignore")[:300] or "没有返回内容"
        raise ProviderError(f"转写接口返回 {error.code}：{detail}") from None
    except urllib.error.URLError as error:
        raise ProviderError(f"连不上转写接口：{error.reason}") from None
    except TimeoutError:
        raise ProviderError("转写请求超时") from None

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        # Some servers answer with plain text when response_format is ignored.
        text = raw.decode("utf-8", "ignore").strip()
        if text:
            return AsrResult(text=text, language=language)
        raise ProviderError("转写接口返回了无法解析的内容") from None

    text = str(data.get("text") or "").strip()
    if not text:
        raise ProviderError("转写接口没有返回文本（可能是静音）")
    return AsrResult(
        text=text,
        language=data.get("language") or language,
        duration=data.get("duration"),
        sentences=data.get("segments") if isinstance(data.get("segments"), list) else [],
        raw={"usage": data.get("usage")},
    )


def probe(record: dict[str, Any]) -> str:
    rate = 16000
    silence = b"\x00\x00" * (rate // 5)
    try:
        transcribe(record, audio.wav_from_pcm(silence, rate), "audio/wav")
    except ProviderError as error:
        if "没有返回文本" in str(error):
            return "连接正常（静音测试没有文本，属正常）"
        raise
    return "连接正常"


__all__ = ["available", "transcribe", "probe"]
