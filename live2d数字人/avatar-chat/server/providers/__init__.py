"""The provider layer: one registry, one entry point per capability.

Every external service the stage talks to is a *provider record* in
`var/config.json`:

    {
      "id": "prov-3f2a1c",
      "kind": "asr" | "tts" | "llm",
      "vendor": "bailian" | "openai" | "edge" | "sapi",
      "name": "百炼 Qwen ASR",
      "baseUrl": "https://dashscope.aliyuncs.com/...",
      "apiKey": "sk-...",
      "model": "qwen-audio-3.1-asr-flash",
      "options": {},
      "enabled": true
    }

`vendor` picks the adapter module; everything else is data. Callers never see a
vendor: the stage asks for "transcribe with this provider", "synthesise with
this provider", "chat with this provider". Adding a vendor is one file plus one
line in the table at the bottom — no call site changes.

Adapters raise `ProviderError` with a message an operator can act on; the admin
console shows it verbatim and the voice path falls back to the next usable
provider instead of going silent.
"""

from __future__ import annotations

import inspect
import time
from dataclasses import dataclass, field
from typing import Any

from .asr import bailian as asr_bailian
from .asr import openai as asr_openai
from .llm import openai as llm_openai
from .tts import bailian as tts_bailian
from .tts import edge as tts_edge
from .tts import minimax as tts_minimax
from .tts import sapi as tts_sapi
from .tts import volc as tts_volc
from .base import AsrResult, Param, ProviderError, Clip, TestSchema


class Unavailable(ProviderError):
    """The provider is configured but cannot run right now (no key, offline)."""


@dataclass
class VendorField:
    key: str
    label: str
    kind: str = "text"  # text | password | number | select | textarea
    required: bool = False
    default: str = ""
    hint: str = ""
    options: list[list[str]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "kind": self.kind,
            "required": self.required,
            "default": self.default,
            "hint": self.hint,
            "options": self.options,
        }


@dataclass
class Vendor:
    """What the admin console needs to render a provider form."""

    id: str
    kind: str
    label: str
    module: Any
    fields: list[VendorField] = field(default_factory=list)
    hint: str = ""
    test: TestSchema = field(default_factory=TestSchema)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.label,
            "hint": self.hint,
            "fields": [item.as_dict() for item in self.fields],
            "test": self.test.as_dict(),
            "available": bool(self.module.available(self.defaults())),
        }

    def defaults(self) -> dict[str, Any]:
        return {item.key: item.default for item in self.fields if item.default}


# 语种下拉：只列这几家中文场景真用得上的，留空表示让服务自己判断。
ASR_LANGUAGES = [
    ["", "自动判断"],
    ["zh", "中文"],
    ["en", "英语"],
    ["ja", "日语"],
    ["ko", "韩语"],
    ["yue", "粤语"],
]

# TTS 情绪：厂商枚举各不相同，这里给的是控制台通用的情感词，
# 由适配器决定要不要往请求里放。
TTS_EMOTIONS = [
    ["", "不指定"],
    ["happy", "开心"],
    ["sad", "难过"],
    ["angry", "生气"],
    ["fearful", "害怕"],
    ["disgusted", "厌恶"],
    ["surprised", "惊讶"],
    ["neutral", "自然"],
    ["calm", "平静"],
    ["whisper", "低语"],
]


def _speed_param(low: float, high: float, default: float = 1.0, hint: str = "") -> Param:
    return Param("speed", "语速", "ratio", low, high, 0.05, default, hint)


def _pitch_param(unit: str, low: float, high: float, step: float, default: float, hint: str = "") -> Param:
    return Param("pitch", "音高", unit, low, high, step, default, hint)


def _volume_param(unit: str, low: float, high: float, step: float, default: float, hint: str = "") -> Param:
    return Param("volume", "音量", unit, low, high, step, default, hint)


# The catalog. This is the single place a new vendor is announced; the console
# renders its form from `fields`, so nothing else has to know about it.
VENDORS: dict[str, Vendor] = {
    "bailian": Vendor(
        id="bailian",
        kind="asr",
        label="阿里云百炼 · Qwen ASR",
        module=asr_bailian,
        hint="识别走 DashScope 多模态接口。音频以 base64 内联上传，单次建议 1 分钟以内。",
        fields=[
            VendorField(
                "baseUrl",
                "接口地址",
                required=True,
                default="https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
                hint="要填 DashScope 原生接口地址，不要填 OpenAI 兼容地址（/compatible-mode/v1 是另一个服务，会 404）。也可填业务空间专属域名：https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
            ),
            VendorField("apiKey", "API Key", kind="password", required=True),
            VendorField(
                "model",
                "模型",
                kind="select",
                default="qwen-audio-3.1-asr-flash",
                options=[
                    ["qwen-audio-3.1-asr-flash", "qwen-audio-3.1-asr-flash（润色 / 说话人分离）"],
                    ["qwen-audio-3.0-asr-flash", "qwen-audio-3.0-asr-flash"],
                ],
            ),
        ],
        test=TestSchema(
            language=True,
            hotwords=True,
            context=True,
            params=[Param("language", "语种", "enum", 0, 0, 1, 0, "留空让服务自己判断。", ASR_LANGUAGES)],
            hint="上传一段音频即可识别。热词会作为 vocabulary 传入，上下文作为前置消息。单次建议 1 分钟以内。",
        ),
    ),
    "openai": Vendor(
        id="openai",
        kind="asr",
        label="OpenAI 兼容 · /audio/transcriptions",
        module=asr_openai,
        hint="任何兼容 OpenAI 转写接口的服务都能用：OpenAI、whisper.cpp 服务、FunASR 网关、各家中转。",
        fields=[
            VendorField("baseUrl", "Base URL", required=True, default="https://api.openai.com/v1"),
            VendorField("apiKey", "API Key", kind="password"),
            VendorField("model", "模型", default="whisper-1"),
        ],
        test=TestSchema(
            language=True,
            hotwords=True,
            params=[Param("language", "语种", "enum", 0, 0, 1, 0, "ISO 639-1 代码，留空由服务判断。", ASR_LANGUAGES)],
            hint="热词会拼成 whisper 的 prompt 先验。语种用 ISO 639-1 代码，留空由服务判断。",
        ),
    ),
    "edge": Vendor(
        id="edge",
        kind="tts",
        label="Edge TTS（在线，免费）",
        module=tts_edge,
        hint="微软 Edge 的在线音色，中文有晓晓、云希等。需要联网，语速 / 音量 / 音高由 SSML 直接控制，无情感枚举。",
        fields=[],
        test=TestSchema(
            voices=True,
            params=[
                _speed_param(0.5, 2.0, hint="换算成 SSML 的 rate 百分比。"),
                _volume_param("percent", -50, 50, 5, 0, "SSML 的 volume 百分比，0 为原始音量。"),
                _pitch_param("hz", -50, 50, 5, 0, "SSML 的 pitch 偏移，单位 Hz。"),
            ],
            hint="Edge 的语速、音量、音高都走 SSML，改完立刻能听出差别。",
        ),
    ),
    "sapi": Vendor(
        id="sapi",
        kind="tts",
        label="Windows SAPI（离线）",
        module=tts_sapi,
        hint="系统自带语音，离线、出音快，音质一般。仅 Windows。",
        fields=[],
        test=TestSchema(
            voices=True,
            params=[
                Param("speed", "语速", "sapi", -10, 10, 1, 0, "SAPI 的 Rate 档位，-10 最慢、10 最快。"),
                Param("volume", "音量", "percent0to100", 0, 100, 5, 100, "SAPI 的 Volume，0–100。"),
            ],
            hint="SAPI 只有语速档位和音量，没有音高控制。",
        ),
    ),
    "tts-bailian": Vendor(
        id="tts-bailian",
        kind="tts",
        label="阿里云百炼 · Qwen-Audio / CosyVoice / Qwen3 / MiniMax",
        module=tts_bailian,
        hint=(
            "百炼把四族语音合成放在同一个 Key 下，端点与参数各不相同，这里按「模型」自动分流："
            "Qwen-Audio 与 CosyVoice 走 SpeechSynthesizer，Qwen3-TTS 与 MiniMax 走多模态接口。"
        ),
        fields=[
            VendorField("apiKey", "API Key", kind="password", required=True),
            VendorField(
                "model",
                "模型",
                kind="select",
                default="qwen-audio-3.1-tts-flash",
                options=[
                    ["qwen-audio-3.1-tts-flash", "qwen-audio-3.1-tts-flash（推荐，音色最多）"],
                    ["qwen-audio-3.1-tts-plus", "qwen-audio-3.1-tts-plus（高质量）"],
                    ["qwen-audio-3.0-tts-flash", "qwen-audio-3.0-tts-flash"],
                    ["qwen-audio-3.0-tts-plus", "qwen-audio-3.0-tts-plus"],
                    ["qwen3-tts-flash", "qwen3-tts-flash（只有语种，无调速）"],
                    ["cosyvoice-v3-flash", "cosyvoice-v3-flash（音色多，可调情绪）"],
                    ["cosyvoice-v3-plus", "cosyvoice-v3-plus"],
                    ["cosyvoice-v2", "cosyvoice-v2（老音色兼容）"],
                    ["cosyvoice-v3.5-flash", "cosyvoice-v3.5-flash（需先复刻音色）"],
                    ["cosyvoice-v3.5-plus", "cosyvoice-v3.5-plus（需先复刻音色）"],
                    ["MiniMax/speech-2.8-hd", "MiniMax/speech-2.8-hd"],
                    ["MiniMax/speech-2.8-turbo", "MiniMax/speech-2.8-turbo"],
                    ["MiniMax/speech-02-hd", "MiniMax/speech-02-hd"],
                    ["MiniMax/speech-02-turbo", "MiniMax/speech-02-turbo"],
                ],
            ),
            VendorField(
                "baseUrl",
                "接口地址（可留空）",
                hint=(
                    "留空按模型自动选端点：Qwen-Audio / CosyVoice 走 "
                    "/services/audio/tts/SpeechSynthesizer，Qwen3-TTS / MiniMax 走 "
                    "/services/aigc/multimodal-generation/generation。"
                ),
            ),
        ],
        test=TestSchema(
            voices=True,
            params=[
                _speed_param(0.5, 2.0, hint="input.rate，1.0 为原速。"),
                _volume_param("volume50", 0, 100, 5, 50, "input.volume，50 为原始音量。"),
                _pitch_param("ratio", 0.5, 2.0, 0.05, 1.0, "input.pitch，1.0 为原始音高。"),
                Param("emotion", "情绪", "enum", 0, 0, 1, 0, "按模型支持的范围生效。", TTS_EMOTIONS),
            ],
            hint="这是百炼的通用兜底参数表；实际每个模型的面板按模型能力自动裁剪。",
        ),
    ),
    "tts-volc": Vendor(
        id="tts-volc",
        kind="tts",
        label="火山引擎 · 豆包语音合成",
        module=tts_volc,
        hint="火山大模型 TTS。AppID + Access Token + Cluster 三件套，缺一不可。",
        fields=[
            VendorField("apiKey", "Access Token", kind="password", required=True),
            VendorField(
                "appId",
                "AppID",
                required=True,
                hint="在火山控制台「语音技术 → 应用管理」里。",
            ),
            VendorField(
                "cluster",
                "Cluster",
                default="volcano_tts",
                hint="大模型音色一般填 volcano_tts；如开通了专属集群请照控制台填。",
            ),
            VendorField("baseUrl", "接口地址（可留空）"),
        ],
        test=TestSchema(
            voices=True,
            params=[
                _speed_param(0.2, 3.0, hint="speed_ratio，1.0 为原速。"),
                _volume_param("ratio", 0.1, 3.0, 0.1, 1.0, "volume_ratio，1.0 为原始音量。"),
                _pitch_param("ratio", 0.5, 2.0, 0.05, 1.0, "pitch_ratio，1.0 为原始音高。"),
            ],
            hint="火山的语速 / 音量 / 音高都是倍率，1.0 表示不变。",
        ),
    ),
    "tts-minimax": Vendor(
        id="tts-minimax",
        kind="tts",
        label="MiniMax · 语音合成",
        module=tts_minimax,
        hint="MiniMax t2a_v2，支持 7 种情绪，适合做「同一句话不同情绪」的数据。",
        fields=[
            VendorField("apiKey", "API Key", kind="password", required=True),
            VendorField("groupId", "GroupId", required=True, hint="MiniMax 控制台的 GroupId。"),
            VendorField(
                "model",
                "模型",
                kind="select",
                default="speech-02-hd",
                options=[
                    ["speech-02-hd", "speech-02-hd（高质量）"],
                    ["speech-02-turbo", "speech-02-turbo（更快）"],
                    ["speech-01-hd", "speech-01-hd"],
                    ["speech-01-turbo", "speech-01-turbo"],
                ],
            ),
            VendorField("baseUrl", "接口地址（可留空）"),
        ],
        test=TestSchema(
            voices=True,
            params=[
                _speed_param(0.5, 2.0),
                _volume_param("ratio", 0.1, 10.0, 0.1, 1.0, "vol，1.0 为原始音量。"),
                _pitch_param("semitone", -12, 12, 1, 0, "pitch，单位半音，0 为原始音高。"),
                Param("emotion", "情绪", "enum", 0, 0, 1, 0, "t2a_v2 支持 7 种情绪。", TTS_EMOTIONS),
            ],
            hint="MiniMax 支持语速、音量、音高（半音）和 7 种情绪。",
        ),
    ),
    "llm-openai": Vendor(
        id="llm-openai",
        kind="llm",
        label="OpenAI 兼容 · /chat/completions",
        module=llm_openai,
        hint="填 base URL 和 key 即可，支持流式。国内各家兼容网关同样适用。",
        fields=[
            VendorField("baseUrl", "Base URL", required=True, default="https://api.openai.com/v1"),
            VendorField("apiKey", "API Key", kind="password"),
            VendorField("model", "模型", default="gpt-4o-mini"),
        ],
        test=TestSchema(
            chat=True,
            params=[
                Param("temperature", "随机度", "float", 0, 2, 0.1, 0.8, "越低越稳定，越高越发散。"),
                Param("maxTokens", "最长回复", "int", 32, 4096, 32, 512, "单次回复的 token 上限。"),
            ],
            hint="对话测试直接打这家的 /chat/completions，流式返回，不经过舞台人设与知识库。",
        ),
    ),
}

BY_KIND: dict[str, list[Vendor]] = {}
for _vendor in VENDORS.values():
    BY_KIND.setdefault(_vendor.kind, []).append(_vendor)

KINDS = ("asr", "tts", "llm")


def catalog() -> dict[str, Any]:
    """Everything the console needs to render provider forms."""
    return {"kinds": list(KINDS), "vendors": [item.as_dict() for item in VENDORS.values()]}


def vendor_of(record: dict[str, Any] | None) -> Vendor | None:
    if not record:
        return None
    return VENDORS.get(str(record.get("vendor") or ""))


def usable(record: dict[str, Any] | None) -> bool:
    """Configured and able to run right now."""
    vendor = vendor_of(record)
    if vendor is None or record is None or record.get("enabled") is False:
        return False
    try:
        return bool(vendor.module.available(record))
    except Exception:
        return False


def schema_for(record: dict[str, Any] | None) -> TestSchema:
    """The knobs this *record* honours, not just this vendor.

    A vendor can carry several model families with different parameters (百炼
    has four). An adapter may expose `test_schema(record)` to narrow the
    vendor-level default down to the selected model; anything it cannot answer
    falls back to the vendor's declared schema.
    """
    vendor = vendor_of(record)
    if vendor is None:
        return TestSchema()
    build = getattr(vendor.module, "test_schema", None)
    if build is not None and record is not None:
        try:
            return build(record)
        except TypeError:
            # 适配器版本比注册表旧（没有这个参数）时退回厂商默认表。
            pass
    return vendor.test


# ---------------------------------------------------------------- entry points


def transcribe(
    record: dict[str, Any],
    audio: bytes,
    mime: str | None,
    *,
    language: str | None = None,
    hotwords: list[str] | None = None,
    context: list[dict[str, str]] | None = None,
    name: str = "",
) -> AsrResult:
    """Speech → text through whichever vendor the record names."""
    vendor = vendor_of(record)
    if vendor is None:
        raise ProviderError(f"未知的识别供应商：{record.get('vendor')}")
    if record.get("enabled") is False:
        raise Unavailable(f"供应商「{record.get('name') or record.get('id')}」已停用")
    started = time.time()
    result = vendor.module.transcribe(
        record,
        audio,
        mime,
        language=language,
        hotwords=hotwords or [],
        context=context or [],
        name=name,
    )
    result.provider = str(record.get("id") or "")
    result.elapsed = round(time.time() - started, 3)
    return result


def synthesize(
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
    vendor = vendor_of(record)
    if vendor is None:
        raise ProviderError(f"未知的语音供应商：{record.get('vendor')}")
    if record.get("enabled") is False:
        raise Unavailable(f"供应商「{record.get('name') or record.get('id')}」已停用")
    knobs: dict[str, Any] = {
        "voice": voice,
        "rate": rate,
        "emotion": emotion,
        "speed": speed,
        "pitch": pitch,
        "volume": volume,
        "language": language,
    }
    # Adapters opt into newer knobs (e.g. 百炼 的 language_hints) one at a time;
    # older ones must not blow up on a keyword they never declared.
    accepted = inspect.signature(vendor.module.synth).parameters
    knobs = {key: value for key, value in knobs.items() if key in accepted}
    return vendor.module.synth(record, text_value, **knobs)


def native_variation(
    record: dict[str, Any] | None,
    *,
    speed: float | None = None,
    pitch: float | None = None,
    volume: float | None = None,
) -> tuple[dict[str, Any], dict[str, float]]:
    """Split a dataset variation into (vendor applies it, ffmpeg must do it).

    The dataset speaks one dialect: speed as a ratio, pitch in semitones, volume
    in dB. Vendors do not. Whatever a vendor can express in its own request is
    converted and handed to it; the rest comes back so the ffmpeg pass applies
    it exactly once. Without this split a Volcengine clip gets sped up twice.
    """
    schema = schema_for(record)
    native: dict[str, Any] = {}
    residual: dict[str, float] = {}

    speed_param = schema.param("speed")
    if speed is not None:
        if speed_param is not None and speed_param.unit == "ratio":
            native["speed"] = speed_param.clamp(speed)
        else:
            residual["speed"] = float(speed)

    pitch_param = schema.param("pitch")
    if pitch is not None:
        if pitch_param is not None and pitch_param.unit == "semitone":
            native["pitch"] = pitch_param.clamp(pitch)
        elif pitch_param is not None and pitch_param.unit == "ratio":
            native["pitch"] = pitch_param.clamp(2.0 ** (float(pitch) / 12.0))
        else:
            residual["pitch"] = float(pitch)

    volume_param = schema.param("volume")
    if volume is not None:
        gain = 10.0 ** (float(volume) / 20.0)
        if volume_param is not None and volume_param.unit == "ratio":
            native["volume"] = volume_param.clamp(gain)
        elif volume_param is not None and volume_param.unit == "percent":
            native["volume"] = volume_param.clamp((gain - 1.0) * 100.0)
        elif volume_param is not None and volume_param.unit == "percent0to100":
            native["volume"] = volume_param.clamp(gain * 100.0)
        elif volume_param is not None and volume_param.unit == "volume50":
            # 百炼的 volume 是 0–100，50 表示原音量，且实测每 +25 约 +3.5 dB：
            # 这是对数刻度，直接按 dB 换算成 50 * 10^(dB/20) 才是对的。
            native["volume"] = volume_param.clamp(50.0 * gain)
        else:
            residual["volume"] = float(volume)

    return native, residual


def chat_stream(
    record: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.8,
    max_tokens: int = 220,
):
    """Yield text deltas. Raises ProviderError before the first delta."""
    vendor = vendor_of(record)
    if vendor is None:
        raise ProviderError(f"未知的大模型供应商：{record.get('vendor')}")
    if record.get("enabled") is False:
        raise Unavailable(f"供应商「{record.get('name') or record.get('id')}」已停用")
    yield from vendor.module.stream(record, messages, temperature=temperature, max_tokens=max_tokens)


def probe(record: dict[str, Any], kind: str) -> str:
    """One tiny round trip for the console's 测试 button."""
    vendor = vendor_of(record)
    if vendor is None:
        raise ProviderError("未知的供应商")
    return vendor.module.probe(record)


__all__ = [
    "AsrResult",
    "Clip",
    "Param",
    "ProviderError",
    "TestSchema",
    "Unavailable",
    "VENDORS",
    "BY_KIND",
    "KINDS",
    "catalog",
    "chat_stream",
    "native_variation",
    "probe",
    "synthesize",
    "transcribe",
    "usable",
    "vendor_of",
]
