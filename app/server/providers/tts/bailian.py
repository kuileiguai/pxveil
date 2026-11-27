"""阿里云百炼非实时语音合成：四族模型，两条端点。

百炼把四家模型放在同一个 API Key 下，但**不是**同一个接口：

  * Qwen-Audio-TTS（qwen-audio-3.1/3.0-tts-*）→ `/services/audio/tts/SpeechSynthesizer`
  * CosyVoice（cosyvoice-v3.5/v3/v2）        → `/services/audio/tts/SpeechSynthesizer`
  * Qwen3-TTS（qwen3-tts-flash）             → `/services/aigc/multimodal-generation/generation`
  * MiniMax（MiniMax/speech-*）              → `/services/aigc/multimodal-generation/generation`

所以按 `model` 前缀分「族」，而不是按「是不是 qwen」分流：`qwen-audio-*` 走
SpeechSynthesizer，只有 `qwen3-tts-*` 走多模态。写反了会 400。

各族能调的参数也不一样，这里用 `test_schema()` 如实声明，管理台只出现真正生效
的滑块；数据集再按 `TestSchema` 的 unit 决定哪些参数由厂商做、哪些留给 ffmpeg。
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
import uuid
from typing import Any

from ..base import Clip, Param, ProviderError, TestSchema, audio_dir
from . import minimax as tts_minimax
from .bailian_voices import MODEL_VOICES

DEFAULT_MODEL = "qwen-audio-3.1-tts-flash"

SPEECH_SYNTHESIZER = "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
MULTIMODAL = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"

# 只有这两族用 SpeechSynthesizer，其余走多模态。
ENDPOINTS = {
    "qwen_audio": SPEECH_SYNTHESIZER,
    "cosy": SPEECH_SYNTHESIZER,
    "qwen3": MULTIMODAL,
    "minimax": MULTIMODAL,
}

# 百炼文档里 CosyVoice 的 instruction 是固定句式，不是自然语言；
# 写错（哪怕意思对）引擎会直接 428。值也只能是这 7 个。
COSY_EMOTIONS = ("happy", "sad", "angry", "fearful", "disgusted", "surprised", "neutral")
COSY_EMOTION_LABELS = {
    "happy": "开心",
    "sad": "难过",
    "angry": "生气",
    "fearful": "害怕",
    "disgusted": "厌恶",
    "surprised": "惊讶",
    "neutral": "自然",
}

# Qwen-Audio 的 instruction 是自然语言，这是实测能生效的写法。
QWEN_EMOTIONS = ("happy", "sad", "angry", "fearful", "disgusted", "surprised", "neutral", "calm")
QWEN_EMOTION_LABELS = {
    **COSY_EMOTION_LABELS,
    "calm": "平静",
}

# MiniMax 直接收枚举；2.8 系列不支持 whisper，按模型再裁一次。
MINIMAX_EMOTIONS = ("happy", "sad", "angry", "fearful", "disgusted", "surprised", "calm", "whisper")

# 语种 / 方言代号。qwen-audio-3.1 与 CosyVoice 用 language_hints（数组，只取第一个）。
LANGUAGE_OPTIONS = [
    ["", "自动判断"],
    ["zh", "中文"],
    ["en", "英语"],
    ["ja", "日语"],
    ["ko", "韩语"],
    ["fr", "法语"],
    ["de", "德语"],
    ["ru", "俄语"],
    ["pt", "葡萄牙语"],
    ["es", "西班牙语"],
    ["it", "意大利语"],
    ["th", "泰语"],
    ["id", "印尼语"],
    ["vi", "越南语"],
    ["ms", "马来语"],
    ["fil", "菲律宾语"],
    ["ar", "阿拉伯语"],
    ["zh-yue", "粤语"],
    ["zh-ne", "东北话"],
    ["zh-ha", "河南话"],
    ["zh-sd", "山东话"],
    ["zh-sc", "四川话"],
    ["zh-cq", "重庆话"],
    ["zh-sh", "上海话"],
    ["zh-sx", "陕西话"],
    ["zh-hb", "湖北话"],
    ["zh-hn", "湖南话"],
    ["zh-jx", "江西话"],
    ["zh-zj", "浙江话"],
    ["other", "其他语种"],
]

# qwen3-tts-flash 只认这套大写语种名，和 language_hints 的代号不是一回事。
QWEN3_LANGUAGE = {
    "zh": "Chinese",
    "en": "English",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "es": "Spanish",
    "ja": "Japanese",
    "ko": "Korean",
    "fr": "French",
    "ru": "Russian",
}


def available(record: dict[str, Any]) -> bool:
    return bool(str(record.get("apiKey") or "").strip())


def _model(record: dict[str, Any]) -> str:
    return str(record.get("model") or "").strip() or DEFAULT_MODEL


def _family(model: str) -> str:
    name = model.strip().lower()
    # 下线的老模型先拦，否则 `cosyvoice-v1` 会被下面的 startswith 吞掉，
    # 变成一个含糊的「没有音色表」而不是「请改选新模型」。
    if name in ("qwen-tts", "qwen-tts-latest"):
        raise ProviderError(
            f"百炼已下线 {model}，请改选 qwen3-tts-flash（或 qwen-audio-3.1-tts-flash）"
        )
    if name == "cosyvoice-v1":
        raise ProviderError("百炼已下线 cosyvoice-v1，请改选 cosyvoice-v3-flash 或 cosyvoice-v2")
    if name.startswith("minimax/"):
        return "minimax"
    if name.startswith("qwen3-tts"):
        return "qwen3"
    if name.startswith("qwen-audio"):
        return "qwen_audio"
    if name.startswith("cosyvoice"):
        return "cosy"
    raise ProviderError(
        f"不认识的百炼 TTS 模型：{model}。可选 qwen-audio-3.1-tts-*、cosyvoice-v3*/v2、"
        "qwen3-tts-flash、MiniMax/speech-*"
    )


def _endpoint(record: dict[str, Any]) -> str:
    explicit = str(record.get("baseUrl") or "").strip()
    if explicit:
        return explicit
    return ENDPOINTS[_family(_model(record))]


def voices(record: dict[str, Any]) -> list[dict[str, str]]:
    """系统音色表。复刻 / 设计音色不在表里，运营仍可在「新音色」里手填 id。"""
    model = _model(record)
    if _family(model) == "minimax":
        return tts_minimax.voices(record)
    return [
        {"id": voice_id, "name": name, "lang": lang}
        for voice_id, name, lang in MODEL_VOICES.get(model, [])
    ]


def _first_voice(record: dict[str, Any]) -> str:
    table = voices(record)
    if table:
        return table[0]["id"]
    model = _model(record)
    if _family(model) == "cosy" and model.startswith("cosyvoice-v3.5"):
        raise ProviderError(
            f"{model} 没有系统音色，只有复刻 / 设计音色：请先在百炼控制台创建音色，"
            "再把 voice id 填到「新音色」里"
        )
    raise ProviderError(f"{model} 没有内置音色表，请在「新音色」里手填 voice id")


def _clamp(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _parse_rate(rate: str | None) -> float:
    """`+10%` / `-5%` → 1.1 / 0.95, the shape the voice records already use."""
    if not rate:
        return 1.0
    try:
        return 1.0 + float(str(rate).replace("%", "").replace("+", "")) / 100.0
    except (TypeError, ValueError):
        return 1.0


def _emotion_param(options: list[list[str]], hint: str) -> Param:
    return Param("emotion", "情绪", "enum", 0, 0, 1, 0, hint, [["", "不指定"], *options])


def _language_param(hint: str) -> Param:
    return Param("language", "语种 / 方言", "enum", 0, 0, 1, 0, hint, LANGUAGE_OPTIONS)


def test_schema(record: dict[str, Any]) -> TestSchema:
    """这个模型真正能调什么。管理台与数据集都按它走，避免出现无效滑块。"""
    model = _model(record)
    family = _family(model)

    if family == "qwen3":
        return TestSchema(
            voices=True,
            params=[
                _language_param(
                    "qwen3-tts-flash 只接受 language_type；语速 / 音量 / 音高接口不支持，"
                    "由数据集管线的 ffmpeg 处理。"
                ),
            ],
            hint=(
                "qwen3-tts-flash 只有音色和语种两个参数，单次最多 600 字。"
                "要调速 / 调音量请靠 ffmpeg 后处理。"
            ),
        )

    if family == "minimax":
        emotions = list(MINIMAX_EMOTIONS)
        if "2.8" in model:
            emotions = [item for item in emotions if item != "whisper"]
        return TestSchema(
            voices=True,
            params=[
                Param("speed", "语速", "ratio", 0.5, 2.0, 0.05, 1.0, "voice_setting.speed，1.0 为原速。"),
                Param("volume", "音量", "ratio", 0.1, 10.0, 0.1, 1.0, "voice_setting.vol，1.0 为原始音量。"),
                Param("pitch", "音高", "semitone", -12, 12, 1, 0, "voice_setting.pitch，单位半音。"),
                _emotion_param(
                    [[item, item] for item in emotions],
                    "voice_setting.emotion，直接传枚举。"
                    + ("2.8 系列不支持 whisper。" if "2.8" in model else ""),
                ),
            ],
            hint="MiniMax 走百炼多模态接口，语速 / 音量 / 音高 / 情绪都在 voice_setting 里。",
        )

    if family == "cosy":
        params = [
            Param("speed", "语速", "ratio", 0.5, 2.0, 0.05, 1.0, "input.rate，1.0 为原速。"),
            Param(
                "volume",
                "音量",
                "volume50",
                0,
                100,
                5,
                50,
                "input.volume，50 为原始音量；0 静音，100 最大。",
            ),
            Param("pitch", "音高", "ratio", 0.5, 2.0, 0.05, 1.0, "input.pitch，1.0 为原始音高。"),
            _language_param("走 language_hints，数组只取第一个。"),
        ]
        if model != "cosyvoice-v2":
            # v2 传 instruction 会 400（实测 Engine 428），所以不给这个滑块。
            params.append(
                _emotion_param(
                    [[item, COSY_EMOTION_LABELS[item]] for item in COSY_EMOTIONS],
                    "走 instruction 的固定句式「你说话的情感是xxx。」，写错会 428；"
                    "只有部分系统音色支持。",
                )
            )
        return TestSchema(
            voices=True,
            params=params,
            hint=(
                "CosyVoice 的语速 / 音量 / 音高都是原生参数；情绪走固定句式的 instruction。"
                "v2 不支持情绪；v3.5 两个模型没有系统音色，需要先复刻或设计音色。"
            ),
        )

    # qwen_audio
    return TestSchema(
        voices=True,
        params=[
            Param("speed", "语速", "ratio", 0.5, 2.0, 0.05, 1.0, "input.rate，1.0 为原速。"),
            Param(
                "volume",
                "音量",
                "volume50",
                0,
                100,
                5,
                50,
                "input.volume，50 为原始音量；0 静音，100 最大。",
            ),
            _emotion_param(
                [[item, QWEN_EMOTION_LABELS[item]] for item in QWEN_EMOTIONS],
                "走 instruction 的自然语言，例如「请用开心的语气说。」。",
            ),
            _language_param("3.1 系列走 language_hints，可指定方言；3.0 只认语种。"),
        ],
        hint=(
            "Qwen-Audio-TTS 的语速 / 音量原生可调；音高会让时长按 1/pitch² 剧烈变化，"
            "所以这里不开放，交给数据集管线的 ffmpeg。"
        ),
    )


def _cosy_instruction(model: str, emotion: str | None) -> str | None:
    if not emotion:
        return None
    if model == "cosyvoice-v2":
        # 实测 v2 传 instruction 会 400（Engine 428），文档也只对 v3 系开放。
        raise ProviderError(
            "cosyvoice-v2 不支持 instruction 控制情绪，请改用 cosyvoice-v3-flash，"
            "或去掉情绪由数据集管线后处理"
        )
    if emotion not in COSY_EMOTIONS:
        raise ProviderError(
            f"CosyVoice 的 instruction 只支持 {'/'.join(COSY_EMOTIONS)}，不支持 {emotion}"
        )
    return f"你说话的情感是{emotion}。"


def _qwen_instruction(emotion: str | None) -> str | None:
    if not emotion:
        return None
    label = QWEN_EMOTION_LABELS.get(emotion)
    if label is None:
        raise ProviderError(
            f"Qwen-Audio-TTS 不支持情绪 {emotion}，可选 {'/'.join(QWEN_EMOTIONS)}"
        )
    return f"请用{label}的语气说。"


def _speech_input(
    record: dict[str, Any],
    family: str,
    text_value: str,
    voice_id: str,
    *,
    rate: str | None,
    emotion: str | None,
    speed: float | None,
    pitch: float | None,
    volume: float | None,
    language: str | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "text": text_value,
        "voice": voice_id,
        "format": "wav",
        "sample_rate": 24000,
    }
    speed_ratio = float(speed) if speed is not None else _parse_rate(rate)
    if abs(speed_ratio - 1.0) > 0.005:
        payload["rate"] = round(_clamp(speed_ratio, 0.5, 2.0, 1.0), 3)
    if volume is not None:
        payload["volume"] = int(round(_clamp(volume, 0, 100, 50)))
    if language:
        payload["language_hints"] = [language]

    if family == "cosy":
        if pitch is not None:
            payload["pitch"] = round(_clamp(pitch, 0.5, 2.0, 1.0), 3)
        instruction = _cosy_instruction(_model(record), emotion)
        if instruction:
            payload["instruction"] = instruction
    else:
        # Qwen-Audio 的 pitch 会把时长按 1/pitch² 压缩（1.5 倍音高只剩 44% 时长），
        # 交给 ffmpeg 的 rubberband 才能只改音高不改时长。
        if pitch is not None and abs(float(pitch) - 1.0) > 0.005:
            raise ProviderError(
                "Qwen-Audio-TTS 的 pitch 会让时长按 1/pitch² 变化，这里不直接下发；"
                "音高请交给数据集管线的 ffmpeg（native_variation 已自动分流）"
            )
        instruction = _qwen_instruction(emotion)
        if instruction:
            payload["instruction"] = instruction
    return payload


def _qwen3_input(
    text_value: str,
    voice_id: str,
    *,
    language: str | None,
) -> dict[str, Any]:
    if len(text_value) > 600:
        raise ProviderError(f"qwen3-tts-flash 单次最多 600 字，这段有 {len(text_value)} 字，请先切句")
    payload: dict[str, Any] = {"text": text_value, "voice": voice_id}
    language_type = QWEN3_LANGUAGE.get(language or "")
    if language_type:
        payload["language_type"] = language_type
    return payload


def _minimax_input(
    record: dict[str, Any],
    text_value: str,
    voice_id: str,
    *,
    rate: str | None,
    emotion: str | None,
    speed: float | None,
    pitch: float | None,
    volume: float | None,
) -> dict[str, Any]:
    model = _model(record)
    speed_ratio = float(speed) if speed is not None else _parse_rate(rate)
    setting: dict[str, Any] = {
        "voice_id": voice_id,
        "speed": round(_clamp(speed_ratio, 0.5, 2.0, 1.0), 2),
        "vol": round(_clamp(volume if volume is not None else 1.0, 0.1, 10.0, 1.0), 2),
        "pitch": int(round(_clamp(pitch if pitch is not None else 0, -12, 12, 0))),
    }
    if emotion:
        if "2.8" in model and emotion == "whisper":
            raise ProviderError(f"{model} 不支持 whisper 情绪，请换 speech-02-hd 或改用其他情绪")
        if emotion in MINIMAX_EMOTIONS:
            setting["emotion"] = emotion
    return {
        "text": text_value,
        "voice_setting": setting,
        "audio_setting": {
            "sample_rate": 24000,
            "bitrate": 128000,
            "format": "wav",
            "channel": 1,
        },
        # 默认是 hex；要 url 必须显式写在这个层级（实测 input 里也认）。
        "output_format": "url",
    }


def _request(record: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(_endpoint(record), data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", f"Bearer {record.get('apiKey')}")
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")[:400]
        raise ProviderError(f"百炼 TTS 返回 {error.code}：{detail}") from None
    except urllib.error.URLError as error:
        raise ProviderError(f"百炼 TTS 连不上：{error.reason}") from None
    except json.JSONDecodeError:
        raise ProviderError("百炼 TTS 返回的不是 JSON") from None


def _download(url: str) -> bytes:
    try:
        with urllib.request.urlopen(url, timeout=90) as response:
            return response.read()
    except (urllib.error.URLError, urllib.error.HTTPError) as error:
        raise ProviderError(f"下载合成音频失败：{error}") from None


def _check_error(data: dict[str, Any]) -> None:
    """两种错误形态：DashScope 顶层 code，以及 MiniMax 的 output.base_resp。"""
    output = data.get("output") or {}
    base_resp = output.get("base_resp") if isinstance(output, dict) else None
    if not isinstance(base_resp, dict):
        base_resp = data.get("base_resp")
    if isinstance(base_resp, dict):
        status = base_resp.get("status_code")
        if status not in (0, None):
            raise ProviderError(
                f"MiniMax 返回错误 {status}：{base_resp.get('status_msg') or '（无说明）'}"
            )
    code = str(data.get("code") or "").strip()
    if code:
        raise ProviderError(
            f"百炼 TTS 返回 {code}：{data.get('message') or '（无说明）'}"
        )


def _extract_audio(data: dict[str, Any]) -> bytes:
    """三种返回体：audio.url、audio.data(base64)、output.data.audio(URL 或 hex)。"""
    output = data.get("output") or {}
    audio = output.get("audio") if isinstance(output, dict) else None
    if isinstance(audio, dict):
        if audio.get("data"):
            return base64.b64decode(audio["data"])
        if audio.get("url"):
            return _download(audio["url"])
    elif isinstance(audio, str) and audio.startswith("http"):
        return _download(audio)

    inner = output.get("data") if isinstance(output, dict) else None
    if isinstance(inner, dict):
        value = str(inner.get("audio") or "").strip()
        if value.startswith("http"):
            return _download(value)
        if value:
            # MiniMax 是 hex（`52494646` = RIFF），不是 base64。
            try:
                return bytes.fromhex(value)
            except ValueError:
                raise ProviderError("MiniMax 返回的音频既不是 URL 也不是十六进制") from None

    url = output.get("audio_url") or data.get("audio_url")
    if url:
        return _download(url)
    raise ProviderError(f"百炼 TTS 没有返回音频：{json.dumps(data, ensure_ascii=False)[:300]}")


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
    language: str | None = None,
) -> Clip | None:
    text_value = (text_value or "").strip()
    if not text_value:
        return None
    model = _model(record)
    family = _family(model)
    voice_id = (voice or "").strip() or _first_voice(record)

    if family == "qwen3":
        payload = {"model": model, "input": _qwen3_input(text_value, voice_id, language=language)}
    elif family == "minimax":
        payload = {
            "model": model,
            "input": _minimax_input(
                record,
                text_value,
                voice_id,
                rate=rate,
                emotion=emotion,
                speed=speed,
                pitch=pitch,
                volume=volume,
            ),
        }
    else:
        payload = {
            "model": model,
            "input": _speech_input(
                record,
                family,
                text_value,
                voice_id,
                rate=rate,
                emotion=emotion,
                speed=speed,
                pitch=pitch,
                volume=volume,
                language=language,
            ),
        }

    data = _request(record, payload)
    _check_error(data)
    audio = _extract_audio(data)
    if len(audio) < 512:
        raise ProviderError("百炼 TTS 返回的音频为空")

    suffix = ".wav" if audio[:4] == b"RIFF" else ".mp3"
    target = audio_dir() / f"bl-{uuid.uuid4().hex[:16]}{suffix}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(audio)

    from ... import tts

    seconds, sample_rate = (
        tts.wav_duration(target) if suffix == ".wav" else (tts._probe_duration(target), 24000)
    )
    if seconds <= 0:
        seconds = max(0.0, len(audio) / 4000.0)
    return Clip(target, seconds, sample_rate or 24000) if seconds > 0 else None


def probe(record: dict[str, Any]) -> str:
    if not available(record):
        raise ProviderError("没有填 API Key")
    model = _model(record)
    clip = synth(record, "你好，我是语音合成测试。", voice=_first_voice(record))
    if clip is None:
        raise ProviderError(f"合成失败，检查 Key 与模型名（{model}）")
    return f"可用，试音 {clip.duration:.2f}s，模型 {model}"
