"""MiniMax 语音合成：`/v1/t2a_v2`，支持情绪和语速/音高/音量。

返回体里 `data.audio` 是十六进制字符串（不是 base64），这是这家接口最容易
踩的坑；写错会得到一个「看起来有内容」的乱码文件。

情绪走 `voice_setting.emotion`，是这家相对别家的优势，数据集正好需要
「同一句话不同情绪」来扩大覆盖。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from typing import Any

from ..base import Clip, ProviderError, audio_dir, option

DEFAULT_BASE = "https://api.minimax.chat/v1/t2a_v2"

VOICES: list[tuple[str, str]] = [
    ("male-qn-qingse", "青涩青年音色（男）"),
    ("male-qn-jingying", "精英青年音色（男）"),
    ("male-qn-badao", "霸道青年音色（男）"),
    ("male-qn-daxuesheng", "青年大学生音色（男）"),
    ("female-shaonv", "少女音色（女）"),
    ("female-yujie", "御姐音色（女）"),
    ("female-chengshu", "成熟女性音色"),
    ("female-tianmei", "甜美女性音色"),
    ("male-qn-qingse-jingpin", "青涩青年音色-beta（男）"),
    ("presenter_male", "男性主持人"),
    ("presenter_female", "女性主持人"),
    ("audiobook_male_1", "男性有声书1"),
    ("audiobook_female_1", "女性有声书1"),
]

# 这家支持的情绪枚举，直接映射到接口。
EMOTIONS = ("happy", "sad", "angry", "fearful", "disgusted", "surprised", "neutral")


def available(record: dict[str, Any]) -> bool:
    return bool(str(record.get("apiKey") or "").strip())


def voices(record: dict[str, Any]) -> list[dict[str, str]]:
    return [{"id": vid, "name": label, "lang": "zh-CN"} for vid, label in VOICES]


def _endpoint(record: dict[str, Any]) -> str:
    base = str(record.get("baseUrl") or "").strip() or DEFAULT_BASE
    # 允许运营只填域名，路径由这里补全。
    if not base.rstrip("/").endswith("/t2a_v2"):
        base = base.rstrip("/") + "/v1/t2a_v2" if base.rstrip("/").endswith("/v1") else base.rstrip("/") + "/t2a_v2"
    return base


def _parse_rate(rate: str | None) -> float:
    if not rate:
        return 1.0
    try:
        return 1.0 + float(str(rate).replace("%", "").replace("+", "")) / 100.0
    except (TypeError, ValueError):
        return 1.0


def synth(
    record: dict[str, Any],
    text_value: str,
    *,
    voice: str | None = None,
    rate: str | None = None,
    emotion: str | None = None,
    speed: float | None = None,
    pitch: float | None = None,
    volume: float | None = None,
) -> Clip | None:
    text_value = (text_value or "").strip()
    if not text_value:
        return None
    group_id = option(record, "groupId")
    if not group_id:
        raise ProviderError("MiniMax 需要在供应商选项里填 GroupId")

    speed_ratio = float(speed) if speed is not None else _parse_rate(rate)
    voice_setting: dict[str, Any] = {
        "voice_id": voice or VOICES[0][0],
        "speed": round(max(0.5, min(2.0, speed_ratio)), 2),
        "vol": round(max(0.1, min(10.0, float(volume or 1.0))), 2),
        "pitch": int(max(-12, min(12, float(pitch or 0)))),
    }
    if emotion and emotion in EMOTIONS:
        voice_setting["emotion"] = emotion

    payload: dict[str, Any] = {
        "model": str(record.get("model") or "speech-02-hd"),
        "text": text_value,
        "stream": False,
        "voice_setting": voice_setting,
        "audio_setting": {
            "sample_rate": 24000,
            "bitrate": 128000,
            "format": "wav",
            "channel": 1,
        },
    }

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    url = f"{_endpoint(record)}?GroupId={urllib.request.quote(group_id)}"
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", f"Bearer {record.get('apiKey')}")
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        raise ProviderError(f"MiniMax TTS 返回 {error.code}：{detail}") from None
    except urllib.error.URLError as error:
        raise ProviderError(f"MiniMax TTS 连不上：{error.reason}") from None
    except json.JSONDecodeError:
        raise ProviderError("MiniMax TTS 返回的不是 JSON") from None

    # 直连 MiniMax 时错误在顶层 base_resp；经百炼转发时它在 output.base_resp。
    # 两种都读，否则会把一条错误当成功、拿着空音频往下走。
    base_resp = data.get("base_resp")
    if not isinstance(base_resp, dict):
        base_resp = (data.get("output") or {}).get("base_resp") or {}
    status = base_resp.get("status_code")
    if status not in (0, None):
        raise ProviderError(f"MiniMax TTS 错误 {status}：{base_resp.get('status_msg') or ''}")

    audio_hex = ((data.get("data") or {}).get("audio")) or ""
    if not audio_hex:
        raise ProviderError(f"MiniMax TTS 没有返回音频：{json.dumps(data, ensure_ascii=False)[:300]}")
    try:
        audio = bytes.fromhex(audio_hex)
    except ValueError:
        raise ProviderError("MiniMax 返回的音频不是十六进制，检查接口版本") from None
    if len(audio) < 512:
        raise ProviderError("MiniMax TTS 返回的音频为空")

    target = audio_dir() / f"mm-{uuid.uuid4().hex[:16]}.wav"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(audio)
    from ... import tts

    seconds, sample_rate = tts.wav_duration(target)
    return Clip(target, seconds, sample_rate or 24000) if seconds > 0 else None


def probe(record: dict[str, Any]) -> str:
    if not available(record):
        raise ProviderError("没有填 API Key")
    clip = synth(record, "你好，我是语音合成测试。")
    if clip is None:
        raise ProviderError("合成失败，检查 Key / GroupId / 模型名")
    return f"可用，试音 {clip.duration:.2f}s"
