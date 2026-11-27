"""阿里云百炼 Qwen-Audio-ASR over the DashScope multimodal endpoint.

Contract (from the official doc):

    POST {baseUrl}
    Authorization: Bearer <key>
    Content-Type: application/json

    {
      "model": "qwen-audio-3.1-asr-flash",
      "input": {"messages": [
          {"role": "user", "content": [{"type": "input_text", "text": "<context>"}]},
          {"role": "assistant", "content": [{"type": "text", "text": "<context>"}]},
          {"role": "user", "content": [{"type": "input_audio",
              "input_audio": {"data": "data:audio/wav;base64,...."}}]}
      ]},
      "parameters": {"format": "wav", "sample_rate": "16000",
                     "vocabulary": {"词": 4}, "language_hints": ["zh"]}
    }

Response:

    {"output": {"text": "...", "sentence": {...}, "sentences": [...]},
     "usage": {"duration": 4}, "request_id": "..."}

Notes that shape this adapter:

  * The audio is uploaded inline as a base64 data URI, so one request carries
    the whole segment. There is no streaming upload; the stage cuts audio with
    VAD first. The doc recommends keeping a single clip under a minute.
  * `X-DashScope-SSE: enable` gives streaming results, but only for
    `qwen-audio-3.0-asr-flash` and only for clips of a minute or longer — not
    useful for turn-by-turn speech, so this adapter stays on the batch call.
  * Hotwords are a `{text: weight}` map. Weight 1–5 nudges, 50 is a "super
    hotword" (max 50 of them). A pre-built `vocabulary_id` can be set in
    options and is merged server-side.
  * Context messages raise accuracy on proper nouns: previous user turns are
    `input_text`, previous assistant turns are `text`, at most 5 of each and
    400 characters total. They must precede the audio message.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from typing import Any

from ... import audio
from ..base import AsrResult, ProviderError

DEFAULT_MODEL = "qwen-audio-3.1-asr-flash"
# The doc caps context at 400 characters across all messages, counting each
# character once; keep a little headroom.
CONTEXT_CHARS = 360
CONTEXT_TURNS = 5
# A single request should stay well under the documented one-minute ceiling.
MAX_SECONDS = 55


def available(record: dict[str, Any]) -> bool:
    return bool(record.get("apiKey")) and bool(record.get("baseUrl") or record.get("model"))


GENERATION_PATH = "/services/aigc/multimodal-generation/generation"
API_PREFIX = "/api/v1"


def _endpoint(record: dict[str, Any]) -> str:
    """Accept a full generation URL, a bare host, or a `/api/v1` base.

    The OpenAI-compatible base (`https://dashscope.aliyuncs.com/compatible-mode/v1`)
    is a different service and 404s on this call, so it is rewritten to the host
    rather than sent as-is.
    """
    base = str(record.get("baseUrl") or "").strip().rstrip("/")
    if not base:
        raise ProviderError("百炼：还没填接口地址")
    lower = base.lower()
    marker = "/compatible-mode"
    if marker in lower:
        base = base[: lower.index(marker)].rstrip("/")
        lower = base.lower()
    if lower.endswith("/generation"):
        return base
    if lower.endswith(API_PREFIX):
        return base + GENERATION_PATH
    # Some other explicit endpoint was pasted; trust it over guessing.
    if "/api/" in lower:
        return base
    return base + API_PREFIX + GENERATION_PATH


def _context_messages(context: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Turn the stage's recent turns into 百炼 context messages.

    Order matters: each round is a user `input_text` then an assistant `text`,
    and the audio message must come last. Only the most recent turns fit inside
    the character budget, so we build backwards from the newest.
    """
    if not context:
        return []
    pairs: list[list[dict[str, str]]] = []
    current: list[dict[str, str]] = []
    for item in context:
        role = item.get("role")
        text = (item.get("content") or "").strip()
        if not text:
            continue
        if role == "user" and current:
            pairs.append(current)
            current = []
        current.append({"role": role, "content": text})
        if len(current) == 2:
            pairs.append(current)
            current = []
    if current:
        pairs.append(current)

    messages: list[dict[str, Any]] = []
    budget = CONTEXT_CHARS
    for pair in reversed(pairs[-CONTEXT_TURNS:]):
        made: list[dict[str, Any]] = []
        for item in pair:
            text = item["content"][:budget]
            if not text:
                break
            budget -= len(text)
            if item["role"] == "user":
                made.append({"role": "user", "content": [{"type": "input_text", "text": text}]})
            else:
                made.append({"role": "assistant", "content": [{"type": "text", "text": text}]})
        if not made:
            break
        messages[:0] = made
        if budget <= 0:
            break
    return messages


def _vocabulary(record: dict[str, Any], hotwords: list[str]) -> dict[str, int] | None:
    options = record.get("options") or {}
    weight = int(options.get("hotwordWeight") or 4)
    weight = max(1, min(5, weight))
    merged: dict[str, int] = {}
    for item in options.get("hotwords") or []:
        if isinstance(item, str) and item.strip():
            merged[item.strip()] = weight
    for item in hotwords:
        word = str(item).strip()
        if word:
            merged[word] = weight
    return merged or None


def _payload(record: dict[str, Any], data_uri: str, fmt: str, rate: int,
             language: str | None, hotwords: list[str], context: list[dict[str, str]]) -> dict[str, Any]:
    options = record.get("options") or {}
    parameters: dict[str, Any] = {"format": fmt}
    if rate:
        parameters["sample_rate"] = str(rate)
    vocabulary = _vocabulary(record, hotwords)
    if vocabulary:
        parameters["vocabulary"] = vocabulary
    if options.get("vocabularyId"):
        parameters["vocabulary_id"] = str(options["vocabularyId"])
    hints = [language] if language else list(options.get("languageHints") or [])
    if hints:
        parameters["language_hints"] = [str(item) for item in hints][:4]
    if options.get("speakerDiarization"):
        parameters["speaker_diarization_enabled"] = True
    if options.get("keepDialect"):
        parameters["keep_dialect"] = True

    messages = _context_messages(context)
    messages.append(
        {
            "role": "user",
            "content": [{"type": "input_audio", "input_audio": {"data": data_uri}}],
        }
    )
    return {
        "model": record.get("model") or DEFAULT_MODEL,
        "input": {"messages": messages},
        "parameters": parameters,
    }


def _error_message(status: int, body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8", "ignore"))
    except json.JSONDecodeError:
        data = {}
    error = data.get("error") if isinstance(data.get("error"), dict) else {}
    code = data.get("code") or error.get("code")
    message = data.get("message") or error.get("message")
    detail = message or body.decode("utf-8", "ignore")[:300] or "没有返回内容"
    # A silent/short clip comes back as a 400 with this code, not as empty text.
    if code == "ASR_RESPONSE_HAVE_NO_WORDS" or "HAVE_NO_WORDS" in detail:
        return "百炼没有识别出内容（可能是静音或音频格式不对）"
    if status == 401:
        return f"百炼鉴权失败（401）：{detail}"
    if status == 429:
        return f"百炼限流（429）：{detail}"
    return f"百炼返回 {status}：{detail}" + (f"（{code}）" if code else "")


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
        payload_audio, fmt, rate = audio.prepare(audio_bytes, mime, name)
    except (ValueError, RuntimeError) as error:
        # A truncated or mislabelled blob must read as a failed recognition, not
        # take the voice socket down with an unhandled exception.
        raise ProviderError(f"音频读不出来：{error}") from None
    if fmt not in audio.BAILIAN_FORMATS:
        # ffmpeg could not convert and the service will not take this container.
        raise ProviderError(f"百炼不支持这种音频格式：{fmt}")
    if rate:
        seconds = len(payload_audio) / float(rate * 2)  # 16-bit mono
        if seconds > MAX_SECONDS:
            raise ProviderError(f"这段音频约 {seconds:.0f} 秒，超过百炼单次建议时长（{MAX_SECONDS} 秒），先按 VAD 切分")

    data_uri = f"data:{audio.mime_for(fmt)};base64,{base64.b64encode(payload_audio).decode('ascii')}"
    body = json.dumps(
        _payload(record, data_uri, fmt, rate, language, hotwords or [], context or []),
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        _endpoint(record),
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {record.get('apiKey')}",
            "Content-Type": "application/json",
            "X-DashScope-SSE": "disable",
        },
    )
    timeout = float(record.get("timeout") or 60)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        raise ProviderError(_error_message(error.code, error.read())) from None
    except urllib.error.URLError as error:
        raise ProviderError(f"连不上百炼：{error.reason}") from None
    except TimeoutError:
        raise ProviderError("百炼请求超时") from None

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProviderError("百炼返回了无法解析的内容") from None

    output = data.get("output") or {}
    text = str(output.get("text") or "").strip()
    sentences = output.get("sentences") or []
    if not text and isinstance(output.get("sentence"), dict):
        text = str(output["sentence"].get("text") or "").strip()
    if not text:
        raise ProviderError("百炼没有识别出内容（可能是静音或音频格式不对）")
    usage = data.get("usage") or {}
    return AsrResult(
        text=text,
        language=language,
        duration=usage.get("duration"),
        sentences=sentences if isinstance(sentences, list) else [],
        raw={"request_id": data.get("request_id"), "usage": usage},
    )


def probe(record: dict[str, Any]) -> str:
    """The console's 测试 button: a 0.2 s silent clip still proves auth works."""
    rate = 16000
    silence = b"\x00\x00" * (rate // 5)
    try:
        transcribe(record, audio.wav_from_pcm(silence, rate), "audio/wav")
    except ProviderError as error:
        if "没有识别出内容" in str(error):
            return "鉴权通过（静音测试没有文本，属正常）"
        raise
    return "鉴权通过"
