"""OpenAI-compatible /chat/completions with streaming.

The one adapter most deployments need: OpenAI itself, DeepSeek, Moonshot,
Qwen's compatible mode, Ollama, and every relay that speaks the same shape.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from ..base import ProviderError


def available(record: dict[str, Any]) -> bool:
    return bool(record.get("baseUrl")) and bool(record.get("apiKey"))


def _endpoint(record: dict[str, Any]) -> str:
    base = str(record.get("baseUrl") or "").strip().rstrip("/")
    if not base:
        raise ProviderError("还没填 Base URL")
    if base.endswith("/chat/completions"):
        return base
    return base + ("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")


def _payload(record: dict[str, Any], messages: list[dict[str, str]],
             temperature: float, max_tokens: int, stream: bool) -> bytes:
    body: dict[str, Any] = {
        "model": record.get("model") or "gpt-4o-mini",
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if stream:
        body["stream"] = True
    options = record.get("options") or {}
    for key in ("top_p", "frequency_penalty", "presence_penalty", "seed"):
        if options.get(key) is not None:
            body[key] = options[key]
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def _request(record: dict[str, Any], payload: bytes, stream: bool) -> urllib.request.Request:
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {record.get('apiKey')}",
    }
    if stream:
        headers["Accept"] = "text/event-stream"
    return urllib.request.Request(_endpoint(record), data=payload, headers=headers)


def _error(error: urllib.error.HTTPError) -> ProviderError:
    detail = error.read().decode("utf-8", "ignore")[:300] or "没有返回内容"
    return ProviderError(f"大模型接口返回 {error.code}：{detail}")


def stream(
    record: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.8,
    max_tokens: int = 220,
):
    """Yield text deltas; a server that ignores `stream` yields one delta."""
    payload = _payload(record, messages, temperature, max_tokens, stream=True)
    timeout = float(record.get("timeout") or 45)
    emitted = False
    try:
        with urllib.request.urlopen(_request(record, payload, True), timeout=timeout) as response:
            content_type = (response.headers.get("Content-Type") or "").lower()
            if "text/event-stream" not in content_type:
                # Not streaming: read the whole body and pull the one message out.
                data = json.loads(response.read().decode("utf-8"))
                text = _message_text(data)
                if text:
                    yield text
                return
            for raw in response:
                line = raw.decode("utf-8", "ignore").strip()
                if not line or not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    delta = json.loads(chunk)["choices"][0].get("delta") or {}
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue
                piece = delta.get("content")
                if piece:
                    emitted = True
                    yield piece
    except urllib.error.HTTPError as error:
        raise _error(error) from None
    except urllib.error.URLError as error:
        raise ProviderError(f"连不上大模型接口：{error.reason}") from None
    except TimeoutError:
        raise ProviderError("大模型请求超时") from None
    if not emitted:
        raise ProviderError("大模型没有返回任何内容")


def _message_text(data: dict[str, Any]) -> str:
    try:
        return str(data["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError):
        return ""


def complete(record: dict[str, Any], messages: list[dict[str, str]],
             *, temperature: float = 0.8, max_tokens: int = 220) -> str:
    payload = _payload(record, messages, temperature, max_tokens, stream=False)
    try:
        with urllib.request.urlopen(_request(record, payload, False), timeout=float(record.get("timeout") or 45)) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise _error(error) from None
    except urllib.error.URLError as error:
        raise ProviderError(f"连不上大模型接口：{error.reason}") from None
    except TimeoutError:
        raise ProviderError("大模型请求超时") from None
    text = _message_text(data)
    if not text:
        raise ProviderError("大模型没有返回内容")
    return text


def probe(record: dict[str, Any]) -> str:
    return complete(record, [{"role": "user", "content": "用一句话打个招呼。"}], max_tokens=40)
