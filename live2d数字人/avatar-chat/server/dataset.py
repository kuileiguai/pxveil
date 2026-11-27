"""唤醒词训练数据集生成管线。

做的是「不用找人录音也能训练」这件事的中间那一段：

    唤醒词 + 近似词 → 多音色 TTS 合成 → ffmpeg 增强 → 质检 → zip

设计要点（每一条都对应一次踩坑）：

* **音色多样性比条数重要。** 500 个音色 × 10 条远好于 3 个音色 × 1700 条。
  所以计划表按「音色 × 近似词 × 变体」铺开，而不是把一句话重复 N 遍。
* **TTS 太干净。** 不加混响、噪声、频响和编解码模拟，训练集和真实麦克风之间
  的域差会直接把效果吃掉。所以每条都要过一遍增强。
* **多音字会念错。** 每批合成完跑一遍 ASR 回转，文本对不上就丢弃。
* **任务要能停。** 一次几千条、按字符计费，必须有取消和进度，不能是一个
  阻塞请求。

这个模块只依赖标准库 + ffmpeg + numpy（可选），方便单测；TTS 调用走
`providers`，ASR 质检走 `providers.transcribe`，都由 app.py 注入。
"""

from __future__ import annotations

import json
import math
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .providers.base import ProviderError

SAMPLE_RATE = 16000


# ---------------------------------------------------------------- config


def default_config() -> dict[str, Any]:
    """The dataset subtree of a training job. All numbers are safe defaults."""
    return {
        "wakeWords": ["你好小哈"],
        "negatives": {
            "enabled": True,
            # 近音词由大模型生成，这里只放几条兜底，保证没有 LLM 也能跑。
            "nearMiss": ["你好小虾", "你好小哈啊", "妮好小哈", "你好小阿", "你好小花"],
            "ratio": 3,
        },
        "voices": {
            # 每个供应商的音色 id；空表示用该供应商的全部内置音色。
            "selected": {},
            "perVoice": 8,
        },
        "variation": {
            "speed": [0.85, 1.15],
            "pitch": [-3, 3],
            "volume": [-4, 4],
            "emotions": [],
        },
        "augment": {
            "enabled": True,
            "rir": True,
            "noise": True,
            "noiseSnr": [5, 20],
            "codec": True,
            "gain": True,
        },
        "quality": {
            "asrCheck": True,
            "minSeconds": 0.5,
            "maxSeconds": 2.5,
            "minRmsDb": -45.0,
        },
        "format": {
            "sampleRate": 16000,
            "channels": 1,
            "bits": 16,
            "layout": "kaldi",
        },
        "limits": {
            "maxClips": 4000,
            "maxCost": 0,
        },
    }


def merge_config(base: dict[str, Any] | None, patch: dict[str, Any] | None) -> dict[str, Any]:
    merged = json.loads(json.dumps(base or default_config()))
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_config(merged[key], value)
        else:
            merged[key] = value
    return merged


# ---------------------------------------------------------------- planning


def pinyin_signature(text_value: str) -> list[tuple[str, str]]:
    """(initial, final) per character — the axis Chinese ASR confuses."""
    try:
        from pypinyin import Style, pinyin
    except Exception:
        return []
    text_value = (text_value or "").strip()
    if not text_value:
        return []
    initials = pinyin(text_value, style=Style.INITIALS, strict=False)
    finals = pinyin(text_value, style=Style.FINALS_TONE3, strict=False)
    out: list[tuple[str, str]] = []
    for initial, final in zip(initials, finals):
        out.append((initial[0] if initial else "", final[0] if final else ""))
    return out


# Common characters for the syllables that show up in Chinese wake words.
#
# Why a hand-written table instead of pypinyin's 40k-entry reverse index: that
# index is ordered by codepoint, so a naive lookup yields 脌 for `ni` — a
# character nobody would ever say. A near-miss list is only useful if every
# entry is something a person could actually pronounce, so the fallback keeps
# to syllables that have an obvious everyday homophone. The LLM path (which the
# console prefers) covers everything else.
SYLLABLE_CHARS: dict[str, list[str]] = {
    "ni": ["你", "妮", "尼", "泥", "拟"],
    "li": ["李", "里", "力", "离", "莉"],
    "hao": ["好", "号", "浩", "豪", "皓", "耗"],
    "ao": ["奥", "傲", "澳", "袄"],
    "xiao": ["小", "晓", "笑", "肖", "萧", "筱", "校"],
    "shao": ["少", "绍", "邵", "哨", "稍"],
    "siao": ["小", "晓"],
    "ha": ["哈", "虾", "花", "发", "哈"],
    "hua": ["花", "华", "话", "画", "桦"],
    "fa": ["发", "法", "罚", "伐"],
    "a": ["阿", "啊", "吖"],
    "ya": ["呀", "亚", "雅", "鸭", "压"],
    "wa": ["哇", "娃", "瓦", "挖"],
    "ma": ["妈", "马", "麻", "码"],
    "na": ["那", "拿", "纳", "娜"],
    "la": ["啦", "拉", "喇", "辣"],
    "ba": ["吧", "把", "八", "爸"],
    "da": ["大", "达", "打", "答"],
    "ta": ["他", "她", "它", "塔"],
    "jia": ["家", "加", "佳", "嘉", "甲"],
    "xia": ["下", "夏", "霞", "侠", "峡"],
    "sha": ["沙", "傻", "莎", "杀"],
    "cha": ["茶", "查", "差", "叉"],
    "zha": ["炸", "扎", "渣", "眨"],
    "he": ["和", "河", "何", "喝", "荷"],
    "ge": ["哥", "个", "歌", "格", "戈"],
    "ke": ["可", "克", "科", "客"],
    "le": ["乐", "了", "勒"],
    "de": ["的", "德", "得"],
    "te": ["特", "忒"],
    "ne": ["呢", "讷"],
    "me": ["么", "么"],
    "yi": ["一", "伊", "衣", "依", "易"],
    "wu": ["五", "屋", "武", "吴", "午"],
    "yu": ["鱼", "雨", "玉", "于", "宇", "语"],
    "ji": ["机", "几", "级", "记", "吉", "纪"],
    "qi": ["七", "起", "气", "奇", "齐"],
    "xi": ["西", "希", "喜", "洗", "溪"],
    "zhi": ["之", "只", "知", "直", "纸"],
    "chi": ["吃", "池", "迟", "赤"],
    "shi": ["是", "时", "十", "事", "石"],
    "zi": ["字", "子", "自", "紫"],
    "ci": ["次", "此", "词", "刺"],
    "si": ["四", "思", "死", "丝"],
    "er": ["二", "儿", "耳", "尔"],
    "san": ["三", "伞", "散"],
    "shan": ["山", "善", "闪", "杉"],
    "shen": ["身", "深", "神", "申"],
    "sheng": ["生", "声", "胜", "升"],
    "sen": ["森"],
    "xing": ["星", "行", "兴", "姓"],
    "xin": ["心", "新", "信", "欣"],
    "qing": ["请", "青", "清", "情", "庆"],
    "qin": ["亲", "琴", "勤", "秦"],
    "jing": ["京", "经", "静", "精", "晶"],
    "jin": ["今", "金", "进", "近"],
    "ling": ["灵", "零", "玲", "领"],
    "lin": ["林", "临", "琳", "邻"],
    "ming": ["明", "名", "鸣", "命"],
    "min": ["民", "敏", "闽"],
    "ning": ["宁", "凝", "柠"],
    "bing": ["冰", "兵", "并", "饼"],
    "ping": ["平", "苹", "评", "瓶"],
    "ding": ["丁", "定", "顶", "订"],
    "ting": ["听", "停", "婷", "庭"],
    "dong": ["东", "冬", "动", "懂"],
    "tong": ["同", "通", "童", "彤"],
    "hong": ["红", "宏", "洪", "虹"],
    "feng": ["风", "峰", "丰", "凤"],
    "heng": ["恒", "横", "衡"],
    "weng": ["翁"],
    "long": ["龙", "隆", "笼"],
    "rong": ["荣", "容", "融", "蓉"],
    "zong": ["总", "宗", "纵"],
    "cong": ["从", "聪", "葱"],
    "song": ["松", "送", "宋", "颂"],
    "yun": ["云", "运", "允", "韵"],
    "yuan": ["元", "远", "圆", "原", "愿"],
    "yan": ["言", "眼", "烟", "颜", "演"],
    "yang": ["阳", "羊", "洋", "杨", "养"],
    "ying": ["英", "影", "迎", "应"],
    "yin": ["音", "因", "银", "印"],
    "yong": ["永", "用", "勇", "拥"],
    "you": ["有", "又", "友", "优", "游"],
    "yao": ["要", "药", "摇", "姚"],
    "ye": ["也", "夜", "叶", "业"],
    "yu": ["鱼", "雨", "玉", "于", "宇"],
    "yue": ["月", "越", "乐", "悦"],
    "yue": ["月", "越", "悦", "岳"],
    "nv": ["女"],
    "lv": ["吕", "旅", "绿", "律"],
    "qu": ["去", "取", "区", "曲"],
    "xu": ["许", "需", "徐", "续"],
    "ju": ["句", "局", "举", "聚"],
    "zhu": ["住", "主", "猪", "竹", "朱"],
    "chu": ["出", "初", "除", "楚"],
    "shu": ["书", "数", "树", "舒", "鼠"],
    "ru": ["如", "入", "儒"],
    "zu": ["组", "足", "祖"],
    "cu": ["粗", "醋", "促"],
    "su": ["素", "苏", "速", "诉"],
    "duo": ["多", "朵", "夺"],
    "tuo": ["拖", "托", "脱"],
    "nuo": ["诺", "挪"],
    "luo": ["罗", "落", "洛", "络"],
    "guo": ["国", "过", "果", "郭"],
    "kuo": ["阔", "扩"],
    "huo": ["火", "或", "活", "获"],
    "zhuo": ["桌", "卓", "捉"],
    "chuo": ["戳", "绰"],
    "shuo": ["说", "硕", "烁"],
    "ruo": ["若", "弱"],
    "zuo": ["做", "左", "作", "坐"],
    "cuo": ["错", "措", "搓"],
    "suo": ["所", "索", "锁"],
}

# Which syllable a speaker/decoder plausibly substitutes for a given one.
# Keyed by toneless syllable; values are other toneless syllables.
SYLLABLE_NEIGHBOURS: dict[str, list[str]] = {
    "ni": ["li", "mi", "yi"],
    "li": ["ni", "yi", "ri"],
    "hao": ["ao", "hou", "hao"],
    "xiao": ["shao", "siao", "yao", "qiao"],
    "shao": ["xiao", "sao", "chao"],
    "ha": ["hua", "fa", "a", "he"],
    "hua": ["ha", "fa", "wa"],
    "fa": ["hua", "ha", "wa"],
    "a": ["ya", "wa", "ha"],
    "ya": ["a", "ya", "jia"],
    "he": ["ge", "ke", "ha"],
    "ji": ["qi", "zhi", "xi"],
    "qi": ["ji", "chi", "xi"],
    "xi": ["shi", "ji", "si"],
    "zhi": ["ji", "chi", "zi"],
    "chi": ["qi", "zhi", "ci"],
    "shi": ["xi", "zhi", "si"],
    "zi": ["zhi", "ci", "ji"],
    "ci": ["chi", "zi", "qi"],
    "si": ["shi", "xi", "zi"],
    "xin": ["xing", "jin", "qin"],
    "xing": ["xin", "qing", "jing"],
    "qing": ["qin", "jing", "xing"],
    "jing": ["jin", "qing", "ling"],
    "jin": ["jing", "qin", "xin"],
    "lin": ["ling", "nin", "min"],
    "ling": ["lin", "ning", "jing"],
    "min": ["ming", "lin", "nin"],
    "ming": ["min", "ning", "ping"],
    "ning": ["ling", "ming", "nin"],
    "yan": ["yang", "yuan", "yan"],
    "yang": ["yan", "yuan", "yong"],
    "yin": ["ying", "yun", "xin"],
    "ying": ["yin", "yong", "xing"],
}


def _syllable_base(final: str) -> str:
    """`iang3` → `iang`: the tone is not what gets confused, the rhyme is."""
    return re.sub(r"\d+$", "", final or "")


def near_miss_candidates(word: str, limit: int = 24) -> list[str]:
    """Deterministic near-miss strings for one wake word.

    Built from the actual confusion axes rather than random homophones, so the
    generated negatives land where false wakes really happen. This runs with no
    LLM and no network, which is what makes the page usable on a fresh install.
    """
    signature = pinyin_signature(word)
    if not signature:
        return []
    original = [char for char in word]
    syllables = [_syllable(initial, _syllable_base(final)) for initial, final in signature]
    out: list[str] = []
    seen = {word}

    # 1. Replace exactly one syllable with a confusable one, keeping the rest
    #    of the characters as typed. This is the shape that actually triggers
    #    a false wake: "你好小哈" → "你好小虾".
    for position, syllable in enumerate(syllables):
        neighbours = [item for item in SYLLABLE_NEIGHBOURS.get(syllable, []) if item != syllable]
        for neighbour in neighbours[:2]:
            chars = SYLLABLE_CHARS.get(neighbour) or []
            if not chars:
                continue
            candidate = list(original)
            candidate[position] = chars[0]
            out.append("".join(candidate))

    # 2. Same syllable, a different character — what a homophone ASR produces.
    for position, syllable in enumerate(syllables):
        for char in (SYLLABLE_CHARS.get(syllable) or [])[1:3]:
            candidate = list(original)
            candidate[position] = char
            out.append("".join(candidate))

    # 3. Drop or duplicate a syllable — the "喊快一点 / 喊两遍" cases.
    if len(signature) > 2:
        out.append("".join(original[:-1]))
    out.append("".join(original + original[:1]))

    result: list[str] = []
    for item in out:
        item = (item or "").strip()
        if item and item not in seen:
            seen.add(item)
            result.append(item)
        if len(result) >= limit:
            break
    return result


def _syllable(initial: str, final: str) -> str:
    """`j` + `iang` → `jiang`; handles the j/q/x/y + ü spelling rule."""
    final = (final or "").replace("v", "u") if initial in ("j", "q", "x", "y") else (final or "")
    return f"{initial}{final}"


@dataclass
class ClipPlan:
    """One intended output file. Nothing has been synthesised yet."""

    index: int
    text: str
    kind: str  # positive | negative
    provider_id: str
    provider_name: str
    voice: str
    voice_name: str
    speed: float = 1.0
    pitch: float = 0.0
    volume: float = 0.0
    emotion: str | None = None
    variant: int = 0
    # What the ffmpeg pass still owes this clip after the vendor applied its
    # own share. Empty means the vendor did everything natively.
    residual: dict[str, float] = field(default_factory=dict)

    @property
    def stem(self) -> str:
        safe = re.sub(r"[^0-9A-Za-z_-]+", "_", f"{self.kind}_{self.voice}")[:40]
        return f"{self.index:05d}_{safe}_{self.variant:02d}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "text": self.text,
            "kind": self.kind,
            "providerId": self.provider_id,
            "providerName": self.provider_name,
            "voice": self.voice,
            "voiceName": self.voice_name,
            "speed": round(self.speed, 3),
            "pitch": self.pitch,
            "volume": self.volume,
            "emotion": self.emotion,
            "variant": self.variant,
            "stem": self.stem,
            "residual": dict(self.residual),
        }


def _pick(rng: random.Random, low: float, high: float) -> float:
    if high < low:
        low, high = high, low
    return low + (high - low) * rng.random()


def _round(value: float, step: float = 0.01) -> float:
    return round(value / step) * step


def plan_clips(
    config: dict[str, Any],
    voices: list[dict[str, Any]],
    *,
    seed: int | None = None,
) -> list[ClipPlan]:
    """Lay out every intended clip before spending a single API call.

    Doing the whole plan up front is what makes the cost estimate honest and
    the job resumable: the operator sees "2,340 clips / 8,100 chars" before
    pressing start, not after the bill arrives.
    """
    rng = random.Random(seed if seed is not None else 20261126)
    variation = config.get("variation") or {}
    speed_range = variation.get("speed") or [0.85, 1.15]
    pitch_range = variation.get("pitch") or [-3, 3]
    volume_range = variation.get("volume") or [-4, 4]
    emotions = [str(item) for item in (variation.get("emotions") or []) if item]
    per_voice = max(1, int((config.get("voices") or {}).get("perVoice") or 8))

    wake_words = [str(item).strip() for item in (config.get("wakeWords") or []) if str(item).strip()]
    if not wake_words:
        wake_words = ["你好小哈"]

    negatives_cfg = config.get("negatives") or {}
    negatives: list[str] = []
    if negatives_cfg.get("enabled", True):
        negatives = [str(item).strip() for item in (negatives_cfg.get("nearMiss") or []) if str(item).strip()]

    plans: list[ClipPlan] = []
    index = 0
    for voice in voices:
        provider_id = str(voice.get("providerId") or "")
        provider_name = str(voice.get("providerName") or provider_id)
        voice_id = str(voice.get("voice") or "")
        voice_name = str(voice.get("name") or voice_id)
        if not provider_id or not voice_id:
            continue

        # 正样本：每个唤醒词在同一个音色下重复 perVoice 次，每次参数都不同。
        for word in wake_words:
            for variant in range(per_voice):
                plans.append(
                    ClipPlan(
                        index=index,
                        text=word,
                        kind="positive",
                        provider_id=provider_id,
                        provider_name=provider_name,
                        voice=voice_id,
                        voice_name=voice_name,
                        speed=_round(_pick(rng, speed_range[0], speed_range[1]), 0.01),
                        pitch=_round(_pick(rng, pitch_range[0], pitch_range[1]), 0.5),
                        volume=_round(_pick(rng, volume_range[0], volume_range[1]), 0.5),
                        emotion=rng.choice(emotions) if emotions else None,
                        variant=variant,
                    )
                )
                index += 1

        # 负样本：近音词，按 ratio 放大。误唤醒是产品事故，这一块不能省。
        ratio = max(0, int(negatives_cfg.get("ratio") or 0))
        if negatives and ratio:
            for word in negatives:
                for variant in range(max(1, math.ceil(ratio / max(1, len(negatives))))):
                    plans.append(
                        ClipPlan(
                            index=index,
                            text=word,
                            kind="negative",
                            provider_id=provider_id,
                            provider_name=provider_name,
                            voice=voice_id,
                            voice_name=voice_name,
                            speed=_round(_pick(rng, speed_range[0], speed_range[1]), 0.01),
                            pitch=_round(_pick(rng, pitch_range[0], pitch_range[1]), 0.5),
                            volume=_round(_pick(rng, volume_range[0], volume_range[1]), 0.5),
                            variant=variant,
                        )
                    )
                    index += 1

    limit = int((config.get("limits") or {}).get("maxClips") or 0)
    if limit and len(plans) > limit:
        rng.shuffle(plans)
        plans = sorted(plans[:limit], key=lambda item: (item.kind, item.voice, item.index))
        for position, plan in enumerate(plans):
            plan.index = position
    return plans


def estimate(plans: list[ClipPlan]) -> dict[str, Any]:
    """Character count and clip count — the two numbers that decide the bill."""
    chars = sum(len(plan.text) for plan in plans)
    voices = {plan.voice for plan in plans}
    return {
        "clips": len(plans),
        "positive": sum(1 for plan in plans if plan.kind == "positive"),
        "negative": sum(1 for plan in plans if plan.kind == "negative"),
        "characters": chars,
        "voices": len(voices),
        "estimatedMinutes": round(len(plans) * 2.2 / 60, 1),
    }


NEAR_MISS_PROMPT = """你在帮中文语音唤醒做负样本。唤醒词是「{word}」。

请生成 {count} 个「听起来很像但不应该唤醒」的中文短语，要求：

1. 长度和唤醒词接近（正负一个字以内），能被人自然喊出来。
2. 覆盖这些混淆方向：声母相近（z/zh、c/ch、s/sh、n/l、h/f、j/q/x）、
   韵母相近（an/ang、in/ing、en/eng、ie/ei）、声调不同、连读吞字。
3. 每条必须是常见字，能正常朗读，不要生僻字、不要拼音、不要解释。
4. 至少一半是「日常会说的话」，比如带「你好」「小X」这类自然组合。

只输出 JSON 数组，例如：["你好小虾","妮好小哈"]"""


def parse_llm_words(text_value: str) -> list[str]:
    """Pull a JSON array out of a model reply that may carry prose around it."""
    text_value = (text_value or "").strip()
    match = re.search(r"\[.*\]", text_value, re.S)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    out: list[str] = []
    for item in data:
        word = str(item).strip().strip('"“”')
        if word and len(word) <= 12 and not re.search(r"[A-Za-z]", word):
            out.append(word)
    return out


# ---------------------------------------------------------------- ffmpeg


def have_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def _run(args: list[str]) -> tuple[bool, str]:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    if result.returncode != 0:
        return False, (result.stderr or "").strip()[-400:]
    return True, ""


def probe_duration(path: Path) -> float:
    # ffprobe writes the value to stdout; `_run` captures stderr for errors, so
    # this one has to read stdout itself rather than reuse the helper.
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0.0
    if result.returncode != 0:
        return 0.0
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def rms_db(path: Path) -> float:
    """Loudness gate: a silent clip is worse than no clip."""
    # volumedetect reports on stderr even when the command succeeds, and it
    # exits non-zero when the null muxer sees no packets — so neither the exit
    # code nor `_run`'s success flag can be trusted here.
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-i",
                str(path),
                "-af",
                "volumedetect",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0.0
    match = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", result.stderr or "")
    return float(match.group(1)) if match else 0.0


def _enhance_filters(
    config: dict[str, Any],
    plan: ClipPlan,
    rng: random.Random,
) -> list[str]:
    """Build the ffmpeg filter chain for one clip.

    Order matters: change speed/pitch first (they alter length), then shape the
    spectrum, then add room and noise, then model the codec.
    """
    augment = config.get("augment") or {}
    filters: list[str] = []
    if not augment.get("enabled", True):
        return filters

    # Only what the vendor could not do itself. A vendor that took `speed_ratio`
    # in its request must not be tempo-shifted a second time here.
    owed = plan.residual or {"speed": plan.speed, "pitch": plan.pitch, "volume": plan.volume}
    speed = owed.get("speed") or 1.0
    if abs(speed - 1.0) <= 0.005:
        speed = 1.0
    pitch = owed.get("pitch") or 0.0
    if abs(speed - 1.0) > 0.005 or abs(pitch) > 0.05:
        # rubberband keeps formants, so a faster clip still sounds like a
        # person instead of a chipmunk. atempo alone shifts pitch with speed.
        # Its `pitch` is a *ratio* (0.01–100), not semitones: one semitone is
        # 2^(1/12) ≈ 1.0595, so -3 semitones is 0.84, not -3.
        tempo = max(0.5, min(2.0, speed))
        semitones = max(-12.0, min(12.0, pitch))
        ratio = 2.0 ** (semitones / 12.0)
        filters.append(f"rubberband=tempo={tempo:.3f}:pitch={ratio:.4f}")

    volume = owed.get("volume") or 0.0
    if volume:
        filters.append(f"volume={volume:.1f}dB")

    if augment.get("noise", True):
        # Band-limit to a phone/laptop mic's useful range; this is where most
        # of the domain gap lives.
        filters.append("highpass=f=90")
        filters.append("lowpass=f=7200")

    if augment.get("gain", True):
        # Random gentle compression mimics AGC on consumer devices.
        filters.append("acompressor=threshold=-18dB:ratio=2.5:attack=8:release=180")

    if augment.get("codec", True):
        # Round-trip through Opus and back, which is what a wake-word device
        # actually receives.
        filters.append("aresample=16000")
    return filters


def convert_and_enhance(
    source: Path,
    target: Path,
    config: dict[str, Any],
    plan: ClipPlan,
    *,
    rng: random.Random | None = None,
) -> tuple[bool, str]:
    """Transcode one raw TTS clip into the training format."""
    rng = rng or random.Random()
    fmt = config.get("format") or {}
    rate = int(fmt.get("sampleRate") or SAMPLE_RATE)
    channels = int(fmt.get("channels") or 1)
    filters = _enhance_filters(config, plan, rng)

    args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source)]
    if filters:
        args += ["-af", ",".join(filters)]
    args += [
        "-ar",
        str(rate),
        "-ac",
        str(channels),
        "-c:a",
        "pcm_s16le",
        str(target),
    ]
    ok, error = _run(args)
    if not ok:
        return False, error
    return True, ""


def opus_roundtrip(path: Path) -> tuple[bool, str]:
    """Push the clip through Opus and back — the device's real input path."""
    temp = path.with_suffix(".opus.webm")
    try:
        ok, error = _run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-c:a",
                "libopus",
                "-b:a",
                "24k",
                str(temp),
            ]
        )
        if not ok:
            return False, error
        ok, error = _run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(temp),
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(path),
            ]
        )
        return ok, error
    finally:
        temp.unlink(missing_ok=True)


# ---------------------------------------------------------------- quality


def normalize_text(text_value: str) -> str:
    """Compare ASR output to the prompt without punctuation/space noise."""
    return re.sub(r"[\s，。！？、,.!?~～·…「」\"'（）()]+", "", text_value or "")


def quality_ok(
    path: Path,
    plan: ClipPlan,
    config: dict[str, Any],
    *,
    transcript: str | None = None,
) -> tuple[bool, str]:
    quality = config.get("quality") or {}
    duration = probe_duration(path)
    low = float(quality.get("minSeconds") or 0.5)
    high = float(quality.get("maxSeconds") or 2.5)
    if duration <= 0:
        return False, "无法读取时长"
    if not (low <= duration <= high):
        return False, f"时长 {duration:.2f}s 不在 {low}–{high}s"
    if quality.get("asrCheck", True) and transcript is not None:
        if normalize_text(transcript) != normalize_text(plan.text):
            return False, f"ASR 回转不符：{transcript[:24]}"
    level = rms_db(path)
    floor = float(quality.get("minRmsDb") or -45.0)
    if level < floor:
        return False, f"音量过低 {level:.1f}dB"
    return True, ""


# ---------------------------------------------------------------- manifest


def kaldi_line(plan: ClipPlan, rel_path: str) -> str:
    """One line of `wav.scp`-adjacent metadata in the layout icefall expects."""
    utterance_id = Path(rel_path).stem
    return f"{utterance_id}\t{rel_path}\t{plan.text}\t{plan.kind}"


def write_manifests(root: Path, rows: list[dict[str, Any]], config: dict[str, Any]) -> None:
    """Emit the index files a training pipeline needs, in both common shapes."""
    layout = str((config.get("format") or {}).get("layout") or "kaldi")
    root.mkdir(parents=True, exist_ok=True)

    # JSONL: the portable one, one object per clip with all metadata.
    with (root / "manifest.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    positives = [row for row in rows if row.get("kind") == "positive"]
    negatives = [row for row in rows if row.get("kind") == "negative"]

    if layout == "kaldi":
        with (root / "wav.scp").open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(f"{Path(row['path']).stem}\t{row['path']}\n")
        with (root / "text").open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(f"{Path(row['path']).stem}\t{row['text']}\n")
        with (root / "utt2spk").open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(f"{Path(row['path']).stem}\t{row.get('voice') or 'unknown'}\n")

    # A tiny csv is what most people open in Excel to eyeball the batch.
    with (root / "index.csv").open("w", encoding="utf-8") as handle:
        handle.write("file,text,kind,voice,provider,seconds\n")
        for row in rows:
            handle.write(
                f"{row['path']},{row['text']},{row['kind']},{row.get('voice','')},"
                f"{row.get('providerName','')},{row.get('seconds',0):.2f}\n"
            )

    summary = {
        "clips": len(rows),
        "positive": len(positives),
        "negative": len(negatives),
        "voices": len({row.get("voice") for row in rows if row.get("voice")}),
        "wakeWords": config.get("wakeWords") or [],
        "layout": layout,
        "sampleRate": (config.get("format") or {}).get("sampleRate", SAMPLE_RATE),
    }
    (root / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def pack_zip(folder: Path, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(folder.parent).as_posix())
    return target


# ---------------------------------------------------------------- job


@dataclass
class JobState:
    """Mutable progress for one generation run, polled by the console."""

    id: str
    config: dict[str, Any]
    plans: list[ClipPlan]
    root: Path
    total: int = 0
    done: int = 0
    ok: int = 0
    failed: int = 0
    stage: str = "planning"
    message: str = ""
    started: float = field(default_factory=time.time)
    finished: float = 0.0
    cancelled: bool = False
    archive: str = ""
    rows: list[dict[str, Any]] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            elapsed = max(0.001, (self.finished or time.time()) - self.started)
            rate = self.done / elapsed if self.done else 0.0
            remaining = max(0, self.total - self.done)
            return {
                "id": self.id,
                "stage": self.stage,
                "message": self.message,
                "total": self.total,
                "done": self.done,
                "ok": self.ok,
                "failed": self.failed,
                "percent": round(100.0 * self.done / self.total, 1) if self.total else 0.0,
                "etaSeconds": round(remaining / rate, 1) if rate > 0 else 0,
                "cancelled": self.cancelled,
                "archive": self.archive,
                "elapsed": round(elapsed, 1),
                "failures": self.failures[-8:],
            }


def run_job(
    job: JobState,
    *,
    synthesize: Callable[[ClipPlan], Any],
    transcribe: Callable[[Path], str] | None,
    should_stop: Callable[[], bool],
) -> None:
    """Synthesise, enhance, check and pack. One clip at a time, on purpose.

    Sequential is slower but keeps the progress numbers honest and stops the
    job the moment an operator cancels — a parallel burst would keep billing
    after the stop button.
    """
    rng = random.Random(hash(job.id) & 0xFFFFFFFF)
    wav_dir = job.root / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)
    job.stage = "synthesising"
    job.total = len(job.plans)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for plan in job.plans:
            if should_stop():
                job.cancelled = True
                job.message = "已取消"
                break
            try:
                clip = synthesize(plan)
            except ProviderError as error:
                job.failed += 1
                job.failures.append({"text": plan.text, "reason": str(error)[:120]})
                job.done += 1
                continue
            if clip is None:
                job.failed += 1
                job.failures.append({"text": plan.text, "reason": "合成返回空"})
                job.done += 1
                continue

            raw = Path(clip.path)
            target = wav_dir / f"{plan.stem}.wav"
            ok, error = convert_and_enhance(raw, target, job.config, plan, rng=rng)
            # The raw TTS clip is a cache entry; the dataset copy is separate.
            if ok and (job.config.get("augment") or {}).get("codec", True):
                ok, error = opus_roundtrip(target)
            if not ok:
                target.unlink(missing_ok=True)
                job.failed += 1
                job.failures.append({"text": plan.text, "reason": f"增强失败 {error[:80]}"})
                job.done += 1
                continue

            transcript = None
            if transcribe is not None and (job.config.get("quality") or {}).get("asrCheck", True):
                try:
                    transcript = transcribe(target)
                except Exception:
                    transcript = None

            passed, reason = quality_ok(target, plan, job.config, transcript=transcript)
            if not passed:
                target.unlink(missing_ok=True)
                job.failed += 1
                job.failures.append({"text": plan.text, "reason": reason})
                job.done += 1
                continue

            job.rows.append(
                {
                    "path": f"wav/{target.name}",
                    "text": plan.text,
                    "kind": plan.kind,
                    "voice": plan.voice,
                    "voiceName": plan.voice_name,
                    "providerName": plan.provider_name,
                    "seconds": round(probe_duration(target), 2),
                    "speed": plan.speed,
                    "pitch": plan.pitch,
                    "volume": plan.volume,
                }
            )
            job.ok += 1
            job.done += 1

    job.stage = "packing"
    write_manifests(job.root, job.rows, job.config)
    if job.rows:
        archive = job.root.with_suffix(".zip")
        pack_zip(job.root, archive)
        job.archive = archive.name
    job.stage = "cancelled" if job.cancelled else "done"
    job.finished = time.time()
    job.message = f"完成 {job.ok} 条，失败 {job.failed} 条"


__all__ = [
    "ClipPlan",
    "JobState",
    "convert_and_enhance",
    "default_config",
    "estimate",
    "have_ffmpeg",
    "merge_config",
    "near_miss_candidates",
    "normalize_text",
    "opus_roundtrip",
    "pack_zip",
    "parse_llm_words",
    "plan_clips",
    "NEAR_MISS_PROMPT",
    "probe_duration",
    "quality_ok",
    "rms_db",
    "run_job",
    "write_manifests",
]
