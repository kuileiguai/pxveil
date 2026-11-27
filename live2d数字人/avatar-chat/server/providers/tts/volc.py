"""火山引擎（豆包）语音合成：V1 大模型 TTS，HTTP 一次性返回。

鉴权是火山自己的一套：AppID + Access Token + Cluster，三个都必填，和
普通 Bearer 不一样。返回体里 `data` 是 base64 的音频，直接落盘。

这里用 `https://openspeech.bytedance.com/api/v1/tts` 的同步接口，不做流式：
数据集要的是「一条一条落文件」，流式反而要多写一套分片拼接。
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
import uuid
from typing import Any

from ..base import Clip, ProviderError, audio_dir, option

DEFAULT_BASE = "https://openspeech.bytedance.com/api/v1/tts"

# 大模型语音合成常用的中文音色。id 会随账号开通情况变化，
# 运营可以在音色下拉里手填。
VOICES: list[tuple[str, str]] = [
    ("zh_female_shuangkuaisisi_moon_bigtts", "爽快思思（女 · 活泼）"),
    ("zh_female_cancan_mars_bigtts", "灿灿（女 · 知性）"),
    ("zh_female_wanwanxiaohe_moon_bigtts", "湾湾小何（女 · 温柔）"),
    ("zh_female_tianmeixiaoyuan_moon_bigtts", "甜美小源（女 · 甜）"),
    ("zh_female_qingxinnvsheng_mars_bigtts", "清新女声"),
    ("zh_male_beijingxiaoye_moon_bigtts", "北京小爷（男 · 京腔）"),
    ("zh_male_yangguangqingnian_moon_bigtts", "阳光青年（男）"),
    ("zh_male_jingqiangkanye_moon_bigtts", "京腔侃爷（男）"),
    ("zh_male_shaonianzixin_moon_bigtts", "少年梓辛（男 · 少年）"),
    ("zh_male_chunhouyueyuan_moon_bigtts", "醇厚悦元（男 · 浑厚）"),
]


def available(record: dict[str, Any]) -> bool:
    return bool(str(record.get("apiKey") or "").strip() and option(record, "appId"))


def voices(record: dict[str, Any]) -> list[dict[str, str]]:
    return [{"id": vid, "name": label, "lang": "zh-CN"} for vid, label in VOICES]


def _endpoint(record: dict[str, Any]) -> str:
    return str(record.get("baseUrl") or "").strip() or DEFAULT_BASE


def _cluster(record: dict[str, Any]) -> str:
    return option(record, "cluster", "volcano_tts")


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
    app_id = option(record, "appId")
    if not app_id:
        raise ProviderError("火山 TTS 需要在供应商选项里填 AppID")

    speed_ratio = float(speed) if speed is not None else _parse_rate(rate)
    payload: dict[str, Any] = {
        "app": {
            "appid": app_id,
            "token": str(record.get("apiKey") or ""),
            "cluster": _cluster(record),
        },
        "user": {"uid": "avatar-dataset"},
        "audio": {
            "voice_type": voice or VOICES[0][0],
            "encoding": "wav",
            "rate": 24000,
            "speed_ratio": round(max(0.2, min(3.0, speed_ratio)), 2),
            "volume_ratio": round(max(0.1, min(3.0, float(volume or 1.0))), 2),
            "pitch_ratio": round(max(0.5, min(2.0, float(pitch or 1.0))), 2),
        },
        "request": {
            "reqid": uuid.uuid4().hex,
            "text": text_value,
            "text_type": "plain",
            "operation": "query",
            "with_frontend": 1,
            "frontend_type": "unitTson",
        },
    }

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(_endpoint(record), data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    # 火山同时看 Authorization 和请求体里的 token，两处都要给。
    request.add_header("Authorization", f"Bearer;{record.get('apiKey')}")
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        raise ProviderError(f"火山 TTS 返回 {error.code}：{detail}") from None
    except urllib.error.URLError as error:
        raise ProviderError(f"火山 TTS 连不上：{error.reason}") from None
    except json.JSONDecodeError:
        raise ProviderError("火山 TTS 返回的不是 JSON") from None

    code = data.get("code")
    if code not in (0, 3000, None):
        raise ProviderError(f"火山 TTS 错误 {code}：{data.get('message') or ''}")
    raw = data.get("data")
    if not raw:
        raise ProviderError(f"火山 TTS 没有返回音频：{json.dumps(data, ensure_ascii=False)[:300]}")
    audio = base64.b64decode(raw)
    if len(audio) < 512:
        raise ProviderError("火山 TTS 返回的音频为空")

    target = audio_dir() / f"volc-{uuid.uuid4().hex[:16]}.wav"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(audio)
    from ... import tts

    seconds, sample_rate = tts.wav_duration(target)
    return Clip(target, seconds, sample_rate or 24000) if seconds > 0 else None


def probe(record: dict[str, Any]) -> str:
    if not available(record):
        raise ProviderError("需要 AppID + Access Token")
    clip = synth(record, "你好，我是语音合成测试。")
    if clip is None:
        raise ProviderError("合成失败，检查 AppID / Token / Cluster")
    return f"可用，试音 {clip.duration:.2f}s"
