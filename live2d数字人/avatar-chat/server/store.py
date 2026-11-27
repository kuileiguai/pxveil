"""JSON config store: stages, models, providers, voices, knowledge, rules,
glossary, speakers.

One file, atomic writes, and a lock. Small enough to read by hand, which matters
when the admin console and the stage service both write to it.

Providers are the one place external services are described:

    providers: {id: {id, kind: asr|tts|llm, vendor, name, baseUrl, apiKey,
                     model, options, enabled}}

A voice is a binding of a TTS provider plus a concrete voice name; a stage
points at a voice, an ASR provider and an LLM provider by id. Older configs
(separate `llms` records, voices carrying an `engine` name) are migrated on load
so an existing var/config.json keeps working.
"""

from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from .life import default_life

SCHEMA_VERSION = 2

DEFAULT_STAGE = {
    "id": "default",
    "name": "主舞台",
    "modelId": None,
    "voiceId": None,
    "replySource": "rules",
    # Provider ids. `llmId` is the pre-provider name and is still read as a
    # fallback so old stages do not lose their model.
    "llmProviderId": None,
    "llmId": None,
    "asrProviderId": None,
    "persona": "鲸鱼娘",
    "greeting": "你好呀，我是鲸鱼娘。",
    # What the stage looks like and how it behaves. Kept flat so the admin form
    # and the /api/config payload stay easy to read.
    "knowledgeEnabled": True,
    "rulesEnabled": True,
    "suggestions": ["你是谁？", "讲个笑话", "现在几点了？", "给我讲个故事", "你能做什么？"],
    "scene": {
        "background": None,
        "bgm": None,
        "bgmVolume": 0.35,
        "overlay": None,
        "transparent": False,
    },
    "camera": {
        "preset": "full",
        "zoom": 1.0,
        "x": 0.0,
        "y": 0.0,
    },
    "subtitle": {
        "enabled": True,
        "size": 17,
        "color": "#f2f3f5",
        "position": "bottom",
        "showSpeaker": True,
    },
    # B 组：角色生命感。节拍在页面跑，主动说话和情绪状态由 server/life.py 管。
    "life": default_life(),
    # Voice input. Off until an ASR provider is bound and the page asks for the
    # microphone; the stage still works with typed input when it is off.
    "voice": {
        "enabled": False,
        "language": "zh",
        "hotwords": [],
        "bargeIn": True,
        "contextTurns": 3,
        # A0 唤醒：本地 sherpa-onnx KWS。关掉时舞台只有按住说话 + 文字。
        "wake": {
            "enabled": False,
            "keywords": ["你好小哈", "小哈小哈"],
            "threshold": 0.25,
            "score": 1.5,
            # 唤醒后免唤醒连续对话的窗口；超时回到待机，重新喊名字。
            "conversationSeconds": 20,
        },
        # A1 端点检测：本地 silero VAD。
        "vad": {
            "threshold": 0.5,
            "minSpeechMs": 200,
            "minSilenceMs": 600,
            "maxSpeechMs": 15000,
        },
        # A8 垫场响应：慢任务空窗先开口 + 思考动作。纯逻辑，复用 utterance 队列。
        "filler": {
            "enabled": True,
            "delayMs": 800,
            "phrases": ["让我想想哈", "我查一下哈", "稍等一下哦"],
            "thinkingAction": "tilt",
            "cooldownMs": 8000,
        },
        # A7 情绪感知：文本侧标注用户情绪，映射到她的表情/安抚动作。
        "emotion": {
            "enabled": False,
            "mapping": {
                "happy": "smile",
                "sad": "sad",
                "angry": "neutral",
                "anxious": "smile",
                "neutral": "",
            },
        },
        # A5 说话人区分：本地声纹比对。声纹是生物特征，注册与比对都不出机。
        "speaker": {
            "enabled": False,
            "ownerOnly": False,
            "threshold": 0.6,
        },
        # A10 多语对话 + 翻译：自动语种识别，译文走 utterance 队列播报。
        "translate": {
            "enabled": False,
            "autoDetect": True,
            "targetLanguage": "zh",
            "providerId": None,
        },
    },
}

# Stable ids for the built-in TTS providers the migration creates, so a voice
# record can point at them and the console can show a real provider card.
BUILTIN_PROVIDERS = {
    "tts-edge": {
        "id": "tts-edge",
        "kind": "tts",
        "vendor": "edge",
        "name": "Edge TTS（在线）",
        "options": {},
        "enabled": True,
    },
    "tts-sapi": {
        "id": "tts-sapi",
        "kind": "tts",
        "vendor": "sapi",
        "name": "Windows SAPI（离线）",
        "options": {},
        "enabled": True,
    },
}


def _blank() -> dict[str, Any]:
    return {
        "version": SCHEMA_VERSION,
        "stages": {"default": dict(DEFAULT_STAGE)},
        "models": {},
        "providers": {key: dict(value) for key, value in BUILTIN_PROVIDERS.items()},
        "voices": {},
        "knowledge": {},
        "rules": {},
        # A11 术语表：一份数据两处用（ASR 热词 + 翻译约束）。
        "glossary": {},
        # A5 声纹注册记录：embedding 本地存，不出机。
        "speakers": {},
    }


def _merge_defaults(defaults: dict[str, Any], value: dict[str, Any]) -> dict[str, Any]:
    """Deep copy `defaults` into `value` without replacing what is already set.

    Lists (beats, reminders) are copied wholesale: an operator who clears every
    beat means "no beats", not "restore the defaults".
    """
    merged: dict[str, Any] = {}
    for key, default in defaults.items():
        if key not in value:
            merged[key] = copy.deepcopy(default)
            continue
        current = value[key]
        if isinstance(default, dict) and isinstance(current, dict):
            merged[key] = _merge_defaults(default, current)
        else:
            merged[key] = copy.deepcopy(current)
    for key, current in value.items():
        if key not in merged:
            merged[key] = copy.deepcopy(current)
    return merged


def _migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Bring a pre-provider config up to the current shape, in place."""
    providers = data.setdefault("providers", {})
    for key, value in BUILTIN_PROVIDERS.items():
        providers.setdefault(key, dict(value))

    # Old `llms` records become llm providers with the same id, so every stage's
    # `llmId` still resolves.
    legacy_llms = data.pop("llms", {}) or {}
    for llm_id, record in legacy_llms.items():
        if not isinstance(record, dict) or llm_id in providers:
            continue
        providers[llm_id] = {
            "id": llm_id,
            "kind": "llm",
            "vendor": "llm-openai",
            "name": record.get("name") or "大模型",
            "baseUrl": record.get("baseUrl") or "",
            "apiKey": record.get("apiKey") or "",
            "model": record.get("model") or "gpt-4o-mini",
            "options": {},
            "enabled": True,
        }

    # Voices used to carry `engine`; point them at the built-in provider and
    # drop the old key so there is one source of truth.
    for record in (data.get("voices") or {}).values():
        if not isinstance(record, dict):
            continue
        if not record.get("providerId"):
            engine = str(record.get("engine") or "sapi").lower()
            record["providerId"] = "tts-edge" if engine == "edge" else "tts-sapi"
        record.pop("engine", None)

    for stage in (data.get("stages") or {}).values():
        if not isinstance(stage, dict):
            continue
        if not stage.get("llmProviderId") and stage.get("llmId"):
            stage["llmProviderId"] = stage.get("llmId")
    return data


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = self._load()

    # ---- io ----

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            data = _blank()
            self._write(data)
            return data
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return _blank()
        base = _blank()
        base.update({k: v for k, v in data.items() if k in base})
        base["version"] = SCHEMA_VERSION
        if not base["stages"]:
            base["stages"] = {"default": dict(DEFAULT_STAGE)}
        migrated = _migrate(base)
        if migrated.get("version") == SCHEMA_VERSION and data.get("version") != SCHEMA_VERSION:
            # Persist the migration once; otherwise every boot re-runs it.
            self._write(migrated)
        return migrated

    def _write(self, data: dict[str, Any]) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def save(self) -> None:
        with self._lock:
            self._write(self._data)

    # ---- generic ----

    def section(self, name: str) -> dict[str, Any]:
        with self._lock:
            return self._data.setdefault(name, {})

    def get(self, section: str, key: str) -> dict[str, Any] | None:
        with self._lock:
            value = self._data.get(section, {}).get(key)
            return dict(value) if isinstance(value, dict) else None

    def put(self, section: str, key: str, value: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            value = dict(value)
            value.setdefault("id", key)
            self._data.setdefault(section, {})[key] = value
            self._write(self._data)
            return dict(value)

    def delete(self, section: str, key: str) -> bool:
        with self._lock:
            bucket = self._data.get(section, {})
            if key not in bucket:
                return False
            del bucket[key]
            self._write(self._data)
            return True

    def all(self, section: str) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._data.get(section, {}).items() if isinstance(v, dict)}

    # ---- providers ----

    def providers(self, kind: str | None = None) -> dict[str, dict[str, Any]]:
        records = self.all("providers")
        if kind is None:
            return records
        return {key: value for key, value in records.items() if value.get("kind") == kind}

    def provider(self, provider_id: str | None) -> dict[str, Any] | None:
        if not provider_id:
            return None
        return self.get("providers", provider_id)

    # ---- stages ----

    def stage(self, stage_id: str) -> dict[str, Any] | None:
        stage = self.get("stages", stage_id)
        if stage is None:
            return None
        for key, value in DEFAULT_STAGE.items():
            stage.setdefault(key, value)
        # Nested defaults: an old stage has no `voice` subtree at all, and a
        # shallow setdefault would leave its children missing. Copies, not the
        # module-level dicts, so two stages never share one mutable default.
        defaults = DEFAULT_STAGE["voice"]
        voice_cfg = stage.get("voice")
        if not isinstance(voice_cfg, dict):
            voice_cfg = {}
        for key, value in defaults.items():
            if isinstance(value, dict):
                child = voice_cfg.get(key)
                if not isinstance(child, dict):
                    child = {}
                for sub_key, sub_value in value.items():
                    child.setdefault(sub_key, copy.deepcopy(sub_value))
                voice_cfg[key] = child
            else:
                voice_cfg.setdefault(key, copy.deepcopy(value))
        stage["voice"] = voice_cfg
        # `life` is a second nested tree; merge it the same way so a stage saved
        # before B 组 existed still gets every default without sharing mutable
        # lists between stages.
        life_defaults = DEFAULT_STAGE["life"]
        life_cfg = stage.get("life")
        if not isinstance(life_cfg, dict):
            life_cfg = {}
        stage["life"] = _merge_defaults(life_defaults, life_cfg)
        return stage

    def stages(self) -> dict[str, dict[str, Any]]:
        return self.all("stages")

    # ---- housekeeping ----

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "version": self._data.get("version"),
                "stages": len(self._data.get("stages", {})),
                "models": len(self._data.get("models", {})),
                "providers": len(self._data.get("providers", {})),
                "voices": len(self._data.get("voices", {})),
                "glossary": len(self._data.get("glossary", {})),
                "speakers": len(self._data.get("speakers", {})),
                "path": str(self.path),
                "savedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

