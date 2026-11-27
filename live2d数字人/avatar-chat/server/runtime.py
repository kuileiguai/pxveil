"""Process-wide state shared by every route module.

Everything that outlives a single request lives here: paths, the config store,
the websocket hub, the per-stage conversation memory, the life engine, and the
synthesis helpers the stage and admin routers both call. Keeping it in one
module is what lets the routers stay independent of each other.

Import direction is strictly one-way:

    runtime  <-  routes.stage  <-  routes.admin
             <-  routes.pages
             <-  routes.training

No route module imports another's routes; `admin` imports `stage.post_utterance`
only because the console preview deliberately reuses the business path.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket
from pydantic import BaseModel, Field

from . import dataset, library, life, providers, text, voice
from .knowledge import KnowledgeBase
from .providers.base import ProviderError, TestSchema, configure as configure_providers
from .rules import RuleBook
from .stage import Stage, make_utterance
from .store import DEFAULT_STAGE, Store

logger = logging.getLogger("avatar.stage")

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
WEB = ROOT / "web"
ADMIN = ROOT / "admin"
VAR = ROOT / "var"
AUDIO = VAR / "audio"
CHARACTERS = ASSETS / "characters"
WAKE_ASSETS = ASSETS / "wake"
CONFIG = VAR / "config.json"
LIFE_STATE = VAR / "life-state.json"
DATASET_ROOT = VAR / "datasets"

MODEL_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def local_wake_ready() -> bool:
    """Whether the browser-side wake detector can actually load.

    Built by renderer/build-wake.mjs + tools/pack_wake_wasm.py. When these are
    missing the page falls back to server-side wake, which still works — so a
    fresh checkout is not broken, just less efficient.
    """
    return all(
        (WAKE_ASSETS / name).is_file()
        for name in ("kws-worker.js", "kws-client.js", "preload.data", "preload.js.metadata", "prebuilt/kws.wasm")
    )

store = Store(CONFIG)
configure_providers(AUDIO)
speech_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tts")

# 训练数据集：一次一个任务，进度存在内存里，产物落 var/datasets/<job>/。
# 串行是刻意的——几千条按字符计费，并行会在「取消」之后继续扣钱。
DATASET_JOBS: dict[str, dataset.JobState] = {}
DATASET_LOCK = threading.Lock()


class Hub:
    """Every open page and console, keyed by stage."""

    def __init__(self) -> None:
        self.clients: dict[WebSocket, str] = {}
        self._lock = asyncio.Lock()
        self._send_locks: dict[WebSocket, asyncio.Lock] = {}

    async def add(self, socket: WebSocket, stage_id: str) -> None:
        async with self._lock:
            self.clients[socket] = stage_id
            self._send_locks[socket] = asyncio.Lock()

    async def drop(self, socket: WebSocket) -> None:
        async with self._lock:
            self.clients.pop(socket, None)
            self._send_locks.pop(socket, None)

    async def send(self, socket: WebSocket, event: dict[str, Any]) -> bool:
        lock = self._send_locks.get(socket)
        try:
            payload = json.dumps(event, ensure_ascii=False)
            if lock is None:
                await socket.send_text(payload)
            else:
                async with lock:
                    await socket.send_text(payload)
            return True
        except Exception:
            return False

    async def broadcast(self, stage_id: str, event: dict[str, Any]) -> int:
        async with self._lock:
            targets = [s for s, sid in self.clients.items() if sid == stage_id]
        sent = 0
        for socket in targets:
            if await self.send(socket, event):
                sent += 1
            else:
                await self.drop(socket)
        return sent


hub = Hub()
stages: dict[str, Stage] = {}
conversations: dict[str, list[dict[str, str]]] = {}
HISTORY_LIMIT = 24

knowledge = KnowledgeBase()
rulebook = RuleBook()


def conversation(stage_id: str) -> list[dict[str, str]]:
    return conversations.setdefault(stage_id, [])


def remember(stage_id: str, role: str, content: str) -> None:
    if not content.strip():
        return
    history = conversation(stage_id)
    history.append({"role": role, "content": content})
    del history[:-HISTORY_LIMIT]


def llm_provider(config: dict[str, Any]) -> dict[str, Any] | None:
    """The stage's chosen LLM provider, or None so brain falls back to rules."""
    provider_id = config.get("llmProviderId") or config.get("llmId")
    return store.provider(provider_id)


def resolve_voice(stage: dict[str, Any], voice_id: str | None = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(provider record, voice record) for this stage, falling back to anything usable.

    `voice_id` overrides the stage binding so the console can audition a voice
    that is not the one the stage currently uses.
    """
    voice = store.get("voices", voice_id or stage.get("voiceId") or "")
    provider = store.provider((voice or {}).get("providerId"))
    if not providers.usable(provider):
        # Any usable TTS provider keeps the stage voiced instead of mute.
        provider = next(
            (item for item in store.providers("tts").values() if providers.usable(item)),
            None,
        )
        voice = None
    return provider, voice


async def synth(
    text_value: str, stage: dict[str, Any], voice_id: str | None = None
) -> tuple[str, float] | None:
    provider, voice = resolve_voice(stage, voice_id)
    if provider is None:
        return None
    loop = asyncio.get_running_loop()

    def run() -> Any:
        return providers.synthesize(
            provider,
            text_value,
            voice=(voice or {}).get("voice"),
            rate=(voice or {}).get("rate"),
        )

    try:
        clip = await loop.run_in_executor(speech_pool, run)
    except ProviderError:
        clip = None
    if clip is None:
        # An online engine (Edge) can fail while offline. Fall back to any other
        # usable TTS provider so the stage still has a voice.
        for fallback in store.providers("tts").values():
            if fallback.get("id") == provider.get("id") or not providers.usable(fallback):
                continue
            try:
                clip = await loop.run_in_executor(
                    speech_pool, lambda: providers.synthesize(fallback, text_value)
                )
            except ProviderError:
                clip = None
            if clip is not None:
                break
        if clip is None:
            return None
    return f"/api/audio/{clip.path.name}", clip.duration


async def life_speak(stage_id: str, text_value: str, meta: dict[str, Any]) -> bool:
    """Queue one proactive line. Never interrupts: `enqueue` appends.

    The text still goes through the normal synth + tag path, so proactive lines
    get the same voice, expressions and mapping as a chat reply.
    """
    config = store.stage(stage_id)
    if not config:
        return False
    stage = get_stage(stage_id)
    await hub.broadcast(
        stage_id,
        {
            "type": "life",
            "event": meta.get("event"),
            "text": text_value,
        },
    )
    await _speak(stage_id, stage, config, text_value, source="life")
    if meta.get("expression"):
        await hub.broadcast(stage_id, {"type": "expression", "expression": meta["expression"]})
    return True


def life_pages(stage_id: str) -> int:
    return sum(1 for sid in hub.clients.values() if sid == stage_id)


def life_busy(stage_id: str) -> bool:
    stage = stages.get(stage_id)
    return bool(stage and (stage.speaking or stage.queue))


life_engine = life.LifeEngine(
    LIFE_STATE,
    config_for=lambda stage_id: store.stage(stage_id),
    stages_for=lambda: store.stages(),
    speak=life_speak,
    pages_for=life_pages,
    busy_for=life_busy,
)


def get_stage(stage_id: str) -> Stage:
    stage = stages.get(stage_id)
    if stage is None:
        async def emit(event: dict[str, Any]) -> None:
            await hub.broadcast(stage_id, event)

        stage = Stage(stage_id, emit)
        stages[stage_id] = stage
    return stage


def stage_config(stage_id: str) -> dict[str, Any]:
    config = store.stage(stage_id)
    if config is None:
        raise HTTPException(status_code=404, detail=f"没有这个舞台：{stage_id}")
    return config


def model_record(model_id: str | None) -> dict[str, Any] | None:
    if not model_id:
        return None
    return store.get("models", model_id)


def public_model(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if not record:
        return None
    motions = [dict(item) for item in record.get("motions") or [] if item.get("id")]
    labels = record.get("motionLabels") or {}
    for item in motions:
        if labels.get(item["id"]):
            item["label"] = labels[item["id"]]
    return {
        "id": record.get("id"),
        "name": record.get("name"),
        "format": record.get("format"),
        "url": record.get("url"),
        "cover": record.get("cover"),
        "expressions": record.get("expressions") or [],
        "motionGroups": record.get("motionGroups") or [],
        "motions": motions,
        "motionLabels": dict(labels),
        "lipsync": record.get("lipsync", True),
        "mapping": record.get("mapping") or {"expressions": {}, "actions": {}},
        "view": record.get("view") or {},
        # cdi3 metadata: readable parameter/part names for the motion lab.
        "display": record.get("display") or None,
    }


@asynccontextmanager
async def lifespan(_: FastAPI):
    AUDIO.mkdir(parents=True, exist_ok=True)
    CHARACTERS.mkdir(parents=True, exist_ok=True)
    _bootstrap_models()
    _reload_rules()
    _reload_knowledge()
    life_engine.start()
    try:
        yield
    finally:
        await life_engine.stop()
        speech_pool.shutdown(wait=False)


def _bootstrap_models() -> None:
    """Registers character folders that exist on disk but not in the config."""
    known = store.all("models")
    for folder in CHARACTERS.iterdir():
        if not folder.is_dir():
            continue
        capabilities = library.inspect(folder)
        if not capabilities:
            continue
        if folder.name in known:
            # The folder on disk is the source of truth for what the model can
            # do. Re-sync capabilities on every boot: a record saved by an older
            # build can lack `motions`, or carry a wrong `format` (Rem, a Cubism
            # 2 model, used to be stored as `livliv`). Operator-supplied labels
            # live in `motionLabels`, so replacing `motions` does not lose them.
            record = known[folder.name]
            stale_format = record.get("format") != capabilities["format"]
            record["format"] = capabilities["format"]
            record["url"] = f"/assets/characters/{folder.name}/{capabilities['entry']}"
            record["expressions"] = capabilities["expressions"]
            record["motions"] = capabilities["motions"]
            record["motionGroups"] = capabilities["motionGroups"]
            record["lipsync"] = capabilities["lipsync"]
            record["display"] = capabilities.get("display")
            if stale_format:
                # Ids from the old (wrong) format cannot resolve anyway.
                record["mapping"] = library.default_mapping(capabilities)
            store.put("models", folder.name, record)
            continue
        store.put(
            "models",
            folder.name,
            {
                "id": folder.name,
                "name": capabilities["name"],
                "format": capabilities["format"],
                "url": f"/assets/characters/{folder.name}/{capabilities['entry']}",
                "cover": _cover_for(folder),
                "expressions": capabilities["expressions"],
                "motionGroups": capabilities["motionGroups"],
                "lipsync": capabilities["lipsync"],
                "display": capabilities.get("display"),
                "mapping": library.default_mapping(capabilities),
                "view": {},
                "createdAt": time.time(),
            },
        )
    if not store.stage("default")["modelId"]:
        models = store.all("models")
        if models:
            first = next(iter(models))
            stage = store.stage("default") or dict(DEFAULT_STAGE)
            stage["modelId"] = first
            store.put("stages", "default", stage)


def _cover_for(folder: Path) -> str | None:
    for name in ("cover.webp", "avatar.webp", "preview.webp"):
        if (folder / name).is_file():
            return f"/assets/characters/{folder.name}/{name}"
    return None


class UtteranceIn(BaseModel):
    text: str = ""
    audioUrl: str | None = None
    duration: float | None = None
    expression: str | None = None
    actions: list[str] = Field(default_factory=list)
    cues: list[dict[str, Any]] = Field(default_factory=list)
    priority: str = "queue"
    wait: bool = False
    timeout: float = 120.0
    synthesize: bool = True
    voiceId: str | None = None


def _apply_mapping(stage: dict[str, Any], expression: str | None, actions: list[str]) -> tuple[str | None, list[str]]:
    """Business words -> this model's own ids."""
    record = model_record(stage.get("modelId")) or {}
    mapping = record.get("mapping") or {}
    expr_map = mapping.get("expressions") or {}
    act_map = mapping.get("actions") or {}
    resolved_expr = expr_map.get(expression, expression) if expression else None
    resolved_actions = [act_map.get(a, a) for a in actions]
    return (resolved_expr or None), resolved_actions


async def _speak(
    stage_id: str,
    stage: Stage,
    config: dict[str, Any],
    text_value: str,
    *,
    source: str = "chat",
) -> None:
    """Synthesise one chunk and queue it, honouring the model's tag mapping."""
    for segment in text.split(text_value):
        made = await synth(segment.text, config)
        expression, actions = _apply_mapping(config, segment.expression, segment.actions)
        stage.enqueue(
            make_utterance(
                segment.text,
                audio_url=made[0] if made else None,
                duration=made[1] if made else 0.0,
                expression=expression,
                actions=actions,
                source=source,
            )
        )


def _reload_rules() -> None:
    rulebook.replace(list(store.all("rules").values()))


def _reload_knowledge() -> None:
    knowledge.clear()
    for record in store.all("knowledge").values():
        try:
            doc = knowledge.add(record.get("title") or "", record.get("text") or "", record.get("source") or "text")
        except ValueError:
            continue
        # keep the persisted id so deletes keep matching after a restart
        stored = knowledge.documents.pop(doc.id)
        stored.id = record.get("id") or doc.id
        knowledge.documents[stored.id] = stored
        for chunk in knowledge._chunks:
            if chunk.doc_id == doc.id:
                chunk.doc_id = stored.id


def redact(record: dict[str, Any]) -> dict[str, Any]:
    item = dict(record)
    if item.get("apiKey"):
        item["apiKey"] = "••••" + str(item["apiKey"])[-4:]
        item["hasKey"] = True
    return item


def public_provider(record: dict[str, Any]) -> dict[str, Any]:
    """A provider as the console sees it: key masked, usability resolved."""
    vendor = providers.vendor_of(record)
    item = redact(record)
    item["vendorLabel"] = vendor.label if vendor else record.get("vendor")
    item["kind"] = (vendor.kind if vendor else record.get("kind"))
    item["usable"] = providers.usable(record)
    # A vendor may hold several model families with different knobs (百炼 has
    # four). Ship the narrowed schema so the test bench only offers sliders
    # that this record's model actually honours.
    try:
        item["test"] = providers.schema_for(record).as_dict()
    except Exception:
        # 模型名写错时不要让整个 overview 500：卡片照常渲染，合成时报具体错误。
        item["test"] = vendor.test.as_dict() if vendor else TestSchema().as_dict()
    # The console renders every vendor field as a flat input, so surface the
    # `options` values under their own keys. Without this an operator would
    # see an empty AppID field and a blind save would clear it.
    for key, value in (record.get("options") or {}).items():
        item.setdefault(key, value)
    return item


def dataset_config() -> dict[str, Any]:
    """The saved dataset config, merged over the defaults.

    Kept in `store` under the `dataset` section so it survives a restart and a
    new browser tab sees the same settings.
    """
    saved = dict(store.get("dataset", "config") or {})
    # `store.put` stamps an `id` into every record; it is not part of the
    # config and would otherwise be echoed back to the console.
    saved.pop("id", None)
    return dataset.merge_config(dataset.default_config(), saved)


def dataset_voices(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Every (provider, voice) pair the job should speak with.

    Uses the voice records the operator already curated in 音色, filtered by
    the per-provider selection in the dataset config. Falling back to each
    provider's built-in list keeps a fresh install usable with zero setup.
    """
    selected = (config.get("voices") or {}).get("selected") or {}
    usable_providers = {
        pid: record for pid, record in store.providers("tts").items() if providers.usable(record)
    }
    out: list[dict[str, Any]] = []
    for voice in store.all("voices").values():
        provider_id = str(voice.get("providerId") or "")
        provider = usable_providers.get(provider_id)
        if provider is None or not voice.get("voice"):
            continue
        wanted = selected.get(provider_id)
        if isinstance(wanted, list) and wanted and str(voice.get("voice")) not in wanted:
            continue
        out.append(
            {
                "providerId": provider_id,
                "providerName": provider.get("name") or provider_id,
                "voice": voice.get("voice"),
                "name": voice.get("name") or voice.get("voice"),
            }
        )
    if out:
        return out

    # No voice records yet: enumerate what the providers themselves offer.
    for provider_id, provider in usable_providers.items():
        vendor = providers.vendor_of(provider)
        if vendor is None:
            continue
        try:
            catalog_voices = vendor.module.voices(provider)
        except Exception:
            catalog_voices = []
        wanted = selected.get(provider_id)
        for item in catalog_voices:
            voice_id = str(item.get("id") or "")
            if not voice_id:
                continue
            if isinstance(wanted, list) and wanted and voice_id not in wanted:
                continue
            out.append(
                {
                    "providerId": provider_id,
                    "providerName": provider.get("name") or provider_id,
                    "voice": voice_id,
                    "name": item.get("name") or voice_id,
                }
            )
    return out
