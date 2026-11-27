"""Admin console API: `/admin/api/...`.

Every route here is operator-facing configuration: models, stages, voices,
providers, knowledge, rules, glossary, speakers, and life. The console page
itself is served from `server/app.py`; this module is only the JSON surface.

The one intentional cross-import is `post_utterance`: the console's send box is
documented to take exactly the same path a business process takes, so it calls
the stage handler instead of duplicating the logic.
"""

from __future__ import annotations

import asyncio
import copy
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from .. import dataset, library, life, providers, speaker, vad, voice, wake
from ..providers.base import ProviderError
from ..runtime import (
    CHARACTERS,
    DATASET_JOBS,
    MODEL_ID,
    VAR,
    UtteranceIn,
    _cover_for,
    _reload_rules,
    dataset_config,
    dataset_voices,
    hub,
    knowledge,
    life_busy,
    life_engine,
    life_pages,
    public_provider,
    public_model,
    stage_config,
    stages,
    store,
)
from ..store import DEFAULT_STAGE
from .stage import post_utterance

router = APIRouter()

# ---------------------------------------------------------------- admin api


@router.get("/admin/api/overview")
async def admin_overview():
    return {
        "stats": store.stats(),
        "models": [public_model(item) for item in store.all("models").values()],
        "providers": [public_provider(item) for item in store.providers().values()],
        "voices": list(store.all("voices").values()),
        "stages": list(store.stages().values()),
        "glossary": list(store.all("glossary").values()),
        "speakers": [public_speaker(item) for item in store.all("speakers").values()],
        "catalog": providers.catalog(),
        "life": [
            {
                "stageId": stage_id,
                "enabled": bool((stage.get("life") or {}).get("enabled", True)),
                "proactive": bool(((stage.get("life") or {}).get("proactive") or {}).get("enabled")),
                "state": life_engine.state(stage_id),
            }
            for stage_id, stage in store.stages().items()
        ],
        # Whether the always-on local pieces are installed, so the stage form
        # can warn instead of letting an operator enable a dead switch.
        "voiceRuntime": {
            "wakeReady": wake.available(),
            "vadReady": vad.available(),
            "wakeModel": str(wake.model_dir().name),
            "vadModel": str(vad.model_path().name),
            "speakerReady": speaker.available(),
            "speakerError": speaker.error(),
        },
        "openPages": len(hub.clients),
        "dataset": {
            "ffmpeg": dataset.have_ffmpeg(),
            "voices": len(dataset_voices(dataset_config())),
            "running": [
                job.snapshot()
                for job in DATASET_JOBS.values()
                if job.stage not in ("done", "cancelled", "error")
            ],
        },
    }


@router.get("/admin/api/providers")
async def list_providers(kind: str | None = Query(None)):
    if kind is not None and kind not in providers.KINDS:
        raise HTTPException(status_code=422, detail="kind 只能是 asr / tts / llm")
    return {
        "catalog": providers.catalog(),
        "providers": [public_provider(item) for item in store.providers(kind).values()],
    }


class ProviderIn(BaseModel):
    # Vendors declare their own fields (AppID, GroupId, Cluster…) and the
    # console posts them flat. Keeping the extras lets `_provider_record` move
    # them into `options` instead of pydantic silently dropping them.
    model_config = {"extra": "allow"}

    kind: str
    vendor: str
    name: str = ""
    baseUrl: str | None = None
    apiKey: str | None = None
    model: str | None = None
    options: dict[str, Any] | None = None
    enabled: bool = True


# Columns every provider record already has. Anything else a vendor declares
# (AppID, GroupId, Cluster…) is stored inside `options`, so adding a vendor does
# not need a schema change.
PROVIDER_COLUMNS = {"kind", "vendor", "name", "baseUrl", "apiKey", "model", "options", "enabled"}


def _provider_record(body: ProviderIn, existing: dict[str, Any] | None) -> dict[str, Any]:
    vendor = providers.VENDORS.get(body.vendor)
    if vendor is None:
        raise HTTPException(status_code=422, detail=f"未知的供应商类型：{body.vendor}")
    if vendor.kind != body.kind:
        raise HTTPException(status_code=422, detail=f"{vendor.label} 不是 {body.kind} 供应商")
    record = dict(existing or {})
    # A vendor-specific field may arrive at the top level (that is how the
    # console posts the flat form) or already nested under `options`.
    incoming = body.model_dump(exclude_unset=True)
    extras = {key: value for key, value in incoming.items() if key not in PROVIDER_COLUMNS}
    options = dict(body.options or record.get("options") or {})
    for key, value in extras.items():
        if value in (None, ""):
            options.pop(key, None)
        else:
            options[key] = value
    record.update(
        {
            "kind": body.kind,
            "vendor": body.vendor,
            "name": body.name or vendor.label,
            "enabled": body.enabled,
        }
    )
    for key in ("baseUrl", "model"):
        value = getattr(body, key)
        if value is not None:
            record[key] = value
    # An empty key in the form means "keep the stored one": the console only
    # ever shows a masked value, so a blind save must not wipe it.
    if body.apiKey:
        record["apiKey"] = body.apiKey
    record["options"] = options
    # A blank field means "use the vendor's default" — the console fills the
    # default in, but an API client may post only the key.
    for item in vendor.fields:
        if item.default and not record.get(item.key):
            record[item.key] = item.default
    for item in vendor.fields:
        if not item.required:
            continue
        current = record.get(item.key) or options.get(item.key)
        if not current:
            raise HTTPException(status_code=422, detail=f"{item.label} 必填")
    return record


@router.post("/admin/api/providers")
async def create_provider(body: ProviderIn):
    provider_id = f"{body.kind}-{uuid.uuid4().hex[:6]}"
    record = _provider_record(body, {"id": provider_id})
    return public_provider(store.put("providers", provider_id, record))


@router.patch("/admin/api/providers/{provider_id}")
async def update_provider(provider_id: str, body: ProviderIn):
    existing = store.provider(provider_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="没有这个供应商")
    record = _provider_record(body, existing)
    return public_provider(store.put("providers", provider_id, record))


@router.delete("/admin/api/providers/{provider_id}")
async def delete_provider(provider_id: str):
    record = store.provider(provider_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个供应商")
    in_use = [
        stage.get("name") or stage.get("id")
        for stage in store.stages().values()
        if provider_id in (stage.get("asrProviderId"), stage.get("llmProviderId"))
    ]
    in_use += [
        voice.get("name") or voice.get("id")
        for voice in store.all("voices").values()
        if voice.get("providerId") == provider_id
    ]
    if in_use:
        raise HTTPException(
            status_code=409,
            detail=f"还有 {len(in_use)} 处在用（{'、'.join(str(x) for x in in_use[:3])}），先解绑再删",
        )
    if not store.delete("providers", provider_id):
        raise HTTPException(status_code=404, detail="没有这个供应商")
    return {"ok": True}


@router.post("/admin/api/providers/{provider_id}/test")
async def test_provider(provider_id: str):
    record = store.provider(provider_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个供应商")
    vendor = providers.vendor_of(record)
    try:
        reply = await asyncio.to_thread(providers.probe, record, vendor.kind if vendor else "")
    except Exception as error:
        return {"ok": False, "error": str(error)}
    return {"ok": True, "reply": reply}


@router.get("/admin/api/providers/{provider_id}/voices")
async def provider_voices(provider_id: str):
    record = store.provider(provider_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个供应商")
    vendor = providers.vendor_of(record)
    if vendor is None or vendor.kind != "tts":
        raise HTTPException(status_code=422, detail="只有 TTS 供应商有音色列表")
    try:
        voices = await asyncio.to_thread(vendor.module.voices, record)
    except Exception as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    return {"providerId": provider_id, "available": providers.usable(record), "voices": voices}


class ModelIn(BaseModel):
    name: str | None = None
    cover: str | None = None
    mapping: dict[str, dict[str, str]] | None = None
    motionLabels: dict[str, str] | None = None
    view: dict[str, Any] | None = None


@router.patch("/admin/api/models/{model_id}")
async def update_model(model_id: str, body: ModelIn):
    record = store.get("models", model_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个模型")
    if body.name is not None:
        record["name"] = body.name
    if body.cover is not None:
        record["cover"] = body.cover
    if body.mapping is not None:
        record["mapping"] = body.mapping
    if body.motionLabels is not None:
        record["motionLabels"] = body.motionLabels
    if body.view is not None:
        record["view"] = body.view
    return store.put("models", model_id, record)


@router.delete("/admin/api/models/{model_id}")
async def delete_model(model_id: str):
    if not MODEL_ID.match(model_id):
        raise HTTPException(status_code=422, detail="模型 id 不合法")
    if not store.delete("models", model_id):
        raise HTTPException(status_code=404, detail="没有这个模型")
    folder = CHARACTERS / model_id
    if folder.is_dir():
        shutil.rmtree(folder)
    return {"ok": True}


@router.post("/admin/api/models")
async def upload_model(file: UploadFile = File(...), model_id: str = Query("")):
    name = model_id.strip() or Path(file.filename or "model").stem
    if not MODEL_ID.match(name):
        raise HTTPException(status_code=422, detail="模型 id 只能用字母、数字、_ 和 -")
    if (CHARACTERS / name).exists():
        raise HTTPException(status_code=409, detail=f"模型 {name} 已存在")
    tmp = VAR / f"upload-{uuid.uuid4().hex[:8]}.zip"
    tmp.write_bytes(await file.read())
    try:
        folder = library.install_zip(tmp, CHARACTERS, name)
        capabilities = library.inspect(folder)
        if not capabilities:
            shutil.rmtree(folder, ignore_errors=True)
            raise HTTPException(status_code=422, detail="压缩包里没找到 model.json 或 model3.json")
        record = {
            "id": name,
            "name": capabilities["name"],
            "format": capabilities["format"],
            "url": f"/assets/characters/{name}/{capabilities['entry']}",
            "cover": _cover_for(folder),
            "expressions": capabilities["expressions"],
            "motionGroups": capabilities["motionGroups"],
            "lipsync": capabilities["lipsync"],
            "mapping": library.default_mapping(capabilities),
            "view": {},
            "createdAt": time.time(),
        }
        return store.put("models", name, record)
    finally:
        tmp.unlink(missing_ok=True)


class StageIn(BaseModel):
    name: str | None = None
    modelId: str | None = None
    voiceId: str | None = None
    replySource: str | None = None
    llmProviderId: str | None = None
    asrProviderId: str | None = None
    persona: str | None = None
    greeting: str | None = None
    knowledgeEnabled: bool | None = None
    rulesEnabled: bool | None = None
    suggestions: list[str] | None = None
    scene: dict[str, Any] | None = None
    camera: dict[str, Any] | None = None
    subtitle: dict[str, Any] | None = None
    voice: dict[str, Any] | None = None
    life: dict[str, Any] | None = None


@router.post("/admin/api/stages")
async def create_stage(body: StageIn):
    stage_id = "stage-" + uuid.uuid4().hex[:6]
    # Deep copy: a shallow one would hand every new stage the same mutable
    # `voice` / `scene` dicts from DEFAULT_STAGE.
    record = copy.deepcopy(DEFAULT_STAGE)
    record.update({"id": stage_id, "name": body.name or "新舞台"})
    record.update({k: v for k, v in body.model_dump().items() if v is not None})
    return store.put("stages", stage_id, record)


@router.patch("/admin/api/stages/{stage_id}")
async def update_stage(stage_id: str, body: StageIn):
    record = store.stage(stage_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个舞台")
    # `exclude_unset` distinguishes "field omitted" from "field sent as null":
    # the console clears a binding by sending null, and skipping nulls would
    # make unbinding a provider impossible.
    for key, value in body.model_dump(exclude_unset=True).items():
        if key == "voice" and isinstance(record.get("voice"), dict) and isinstance(value, dict):
            # A partial voice edit must not drop the fields it did not send,
            # including one level down (`wake`, `vad`).
            merged = copy.deepcopy(record["voice"])
            for sub_key, sub_value in value.items():
                if isinstance(sub_value, dict) and isinstance(merged.get(sub_key), dict):
                    merged[sub_key] = {**merged[sub_key], **sub_value}
                else:
                    merged[sub_key] = sub_value
            record["voice"] = merged
            continue
        if key == "life" and isinstance(record.get("life"), dict) and isinstance(value, dict):
            record["life"] = life.merge_life(record["life"], value)
            continue
        record[key] = value
    return store.put("stages", stage_id, record)


@router.delete("/admin/api/stages/{stage_id}")
async def delete_stage(stage_id: str):
    if stage_id == "default":
        raise HTTPException(status_code=422, detail="默认舞台不能删除")
    if not store.delete("stages", stage_id):
        raise HTTPException(status_code=404, detail="没有这个舞台")
    stages.pop(stage_id, None)
    life_engine.forget(stage_id)
    return {"ok": True}


class VoiceIn(BaseModel):
    name: str
    providerId: str
    voice: str | None = None
    rate: str | None = None
    # A6 情感 TTS：情感词 → 厂商 style 参数。Edge/SAPI 无情感控制，映射留空即可；
    # 换支持情感的引擎（CosyVoice 等）时只改这张映射，调用方不动。
    emotion: dict[str, Any] | None = None


@router.post("/admin/api/voices")
async def create_voice(body: VoiceIn):
    provider = store.provider(body.providerId)
    if provider is None:
        raise HTTPException(status_code=422, detail="没有这个语音供应商")
    if provider.get("kind") != "tts":
        raise HTTPException(status_code=422, detail="只有 TTS 供应商能绑成音色")
    voice_id = "voice-" + uuid.uuid4().hex[:6]
    record = body.model_dump()
    record["id"] = voice_id
    return store.put("voices", voice_id, record)


@router.patch("/admin/api/voices/{voice_id}")
async def update_voice(voice_id: str, body: VoiceIn):
    record = store.get("voices", voice_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个音色")
    provider = store.provider(body.providerId)
    if provider is None or provider.get("kind") != "tts":
        raise HTTPException(status_code=422, detail="只有 TTS 供应商能绑成音色")
    record.update(body.model_dump(exclude_unset=True))
    return store.put("voices", voice_id, record)


@router.delete("/admin/api/voices/{voice_id}")
async def delete_voice(voice_id: str):
    if not store.delete("voices", voice_id):
        raise HTTPException(status_code=404, detail="没有这个音色")
    return {"ok": True}


# ---------------------------------------------------------------- voice input


class TranscribeIn(BaseModel):
    stageId: str = "default"
    audioUrl: str | None = None
    language: str | None = None
    hotwords: list[str] | None = None
    useContext: bool = True


@router.post("/admin/api/asr/transcribe")
async def transcribe_upload(
    file: UploadFile = File(...),
    stage_id: str = Query("default", alias="stage"),
    language: str | None = Query(None),
):
    """The console's 识别测试: one audio file in, one transcript out."""
    config = stage_config(stage_id)
    record = store.provider(config.get("asrProviderId"))
    if not providers.usable(record):
        raise HTTPException(status_code=422, detail="这个舞台还没绑定可用的识别供应商")
    data = await file.read()
    try:
        result = await asyncio.to_thread(
            providers.transcribe,
            record,
            data,
            file.content_type,
            language=language or (config.get("voice") or {}).get("language"),
            hotwords=(config.get("voice") or {}).get("hotwords") or [],
            name=file.filename or "",
        )
    except ProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from None
    return {
        "text": result.text,
        "language": result.language,
        "duration": result.duration,
        "sentences": result.sentences,
        "provider": result.provider,
        "elapsed": result.elapsed,
    }


# ---------------------------------------------------------------- knowledge


class KnowledgeIn(BaseModel):
    title: str = ""
    text: str = ""


@router.get("/admin/api/knowledge")
async def list_knowledge():
    docs = [
        {
            "id": doc.id,
            "title": doc.title,
            "chars": len(doc.text),
            "chunks": doc.chunks,
            "createdAt": doc.created_at,
            "source": doc.source,
        }
        for doc in knowledge.documents.values()
    ]
    docs.sort(key=lambda item: item["createdAt"], reverse=True)
    return {"documents": docs, "stats": knowledge.stats()}


@router.post("/admin/api/knowledge")
async def add_knowledge(body: KnowledgeIn):
    try:
        doc = knowledge.add(body.title, body.text)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    record = {
        "id": doc.id,
        "title": doc.title,
        "text": doc.text,
        "source": doc.source,
        "createdAt": doc.created_at,
    }
    store.put("knowledge", doc.id, record)
    return {"id": doc.id, "title": doc.title, "chunks": doc.chunks}


@router.post("/admin/api/knowledge/upload")
async def upload_knowledge(file: UploadFile = File(...), title: str = Query("")):
    raw = await file.read()
    name = title.strip() or Path(file.filename or "资料").stem
    suffix = Path(file.filename or "").suffix.lower()
    if suffix in (".txt", ".md", ".csv", ".json"):
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            content = raw.decode("utf-8", "ignore")
    else:
        raise HTTPException(status_code=422, detail="目前支持 .txt / .md / .csv / .json")
    try:
        doc = knowledge.add(name, content, source=file.filename or "upload")
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    store.put(
        "knowledge",
        doc.id,
        {
            "id": doc.id,
            "title": doc.title,
            "text": doc.text,
            "source": doc.source,
            "createdAt": doc.created_at,
        },
    )
    return {"id": doc.id, "title": doc.title, "chunks": doc.chunks}


@router.delete("/admin/api/knowledge/{doc_id}")
async def remove_knowledge(doc_id: str):
    if not knowledge.remove(doc_id):
        raise HTTPException(status_code=404, detail="没有这份资料")
    store.delete("knowledge", doc_id)
    return {"ok": True}


@router.get("/admin/api/knowledge/search")
async def search_knowledge(q: str = Query(""), limit: int = Query(5, ge=1, le=20)):
    return {"query": q, "hits": knowledge.search(q, limit=limit)}


# ---------------------------------------------------------------- rules


class RuleIn(BaseModel):
    name: str = "未命名规则"
    keywords: list[str] = Field(default_factory=list)
    match: str = "contains"
    reply: str = ""
    expression: str | None = None
    actions: list[str] = Field(default_factory=list)
    cooldown: float = 0.0
    priority: int = 0
    enabled: bool = True


@router.get("/admin/api/rules")
async def list_rules():
    return {"rules": list(store.all("rules").values())}


@router.post("/admin/api/rules")
async def create_rule(body: RuleIn):
    rule_id = "rule-" + uuid.uuid4().hex[:6]
    record = body.model_dump()
    record["id"] = rule_id
    store.put("rules", rule_id, record)
    _reload_rules()
    return record


@router.patch("/admin/api/rules/{rule_id}")
async def update_rule(rule_id: str, body: RuleIn):
    record = store.get("rules", rule_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这条规则")
    record.update(body.model_dump())
    store.put("rules", rule_id, record)
    _reload_rules()
    return record


@router.delete("/admin/api/rules/{rule_id}")
async def delete_rule(rule_id: str):
    if not store.delete("rules", rule_id):
        raise HTTPException(status_code=404, detail="没有这条规则")
    _reload_rules()
    return {"ok": True}


@router.post("/admin/api/preview/utterance")
async def preview(body: UtteranceIn, stage_id: str = Query("default", alias="stage")):
    """The console's send box: same path the business process takes."""
    return await post_utterance(stage_id, body, None)  # type: ignore[arg-type]


# ---------------------------------------------------------------- glossary (A11)


class GlossaryIn(BaseModel):
    term: str
    aliases: list[str] = Field(default_factory=list)
    # 语言码 → 官方外文名，如 {"en": "Big Fat Fish", "ja": "大肥魚"}。
    translations: dict[str, str] = Field(default_factory=dict)
    note: str = ""
    enabled: bool = True


@router.get("/admin/api/glossary")
async def list_glossary():
    return {"glossary": list(store.all("glossary").values())}


@router.post("/admin/api/glossary")
async def create_glossary(body: GlossaryIn):
    if not body.term.strip():
        raise HTTPException(status_code=422, detail="术语不能为空")
    term_id = "term-" + uuid.uuid4().hex[:6]
    record = body.model_dump()
    record["term"] = body.term.strip()
    record["id"] = term_id
    return store.put("glossary", term_id, record)


@router.patch("/admin/api/glossary/{term_id}")
async def update_glossary(term_id: str, body: GlossaryIn):
    record = store.get("glossary", term_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这条术语")
    record.update(body.model_dump())
    record["term"] = str(record.get("term") or "").strip()
    return store.put("glossary", term_id, record)


@router.delete("/admin/api/glossary/{term_id}")
async def delete_glossary(term_id: str):
    if not store.delete("glossary", term_id):
        raise HTTPException(status_code=404, detail="没有这条术语")
    return {"ok": True}


@router.get("/admin/api/glossary/hotwords")
async def glossary_hotwords():
    """术语表派生的 ASR 热词：词条 + 别名。一份数据两处用（A9 热词 / A11 翻译约束）。

    运行时合并进 stage.voice.hotwords 是下一步接线；这里先给管理台一个预览，
    让运营看到「术语表会自动补哪些热词」。
    """
    words: list[str] = []
    for record in store.all("glossary").values():
        if record.get("enabled") is False:
            continue
        term = str(record.get("term") or "").strip()
        if term:
            words.append(term)
        words.extend(str(a).strip() for a in record.get("aliases") or [] if str(a).strip())
    seen: set[str] = set()
    unique = [w for w in words if not (w in seen or seen.add(w))]
    return {"hotwords": unique}


# ---------------------------------------------------------------- speakers (A5)


def public_speaker(record: dict[str, Any]) -> dict[str, Any]:
    """声纹记录给管理台看的样子：embedding 是生物特征，不下发原始向量，
    只告诉运营注册了几条样本、向量维度，够判断「注册成功没有」。"""
    item = dict(record)
    embedding = item.pop("embedding", None)
    item["hasEmbedding"] = bool(embedding)
    item["embeddingDim"] = len(embedding) if isinstance(embedding, list) else 0
    return item


class SpeakerIn(BaseModel):
    name: str
    role: str = "guest"  # owner | guest


@router.get("/admin/api/speakers")
async def list_speakers():
    return {
        "speakers": [public_speaker(item) for item in store.all("speakers").values()],
        "ready": speaker.available(),
        "error": speaker.error(),
    }


@router.post("/admin/api/speakers/enroll")
async def enroll_speaker(
    file: UploadFile = File(...),
    name: str = Query(...),
    role: str = Query("guest"),
):
    """注册声纹：上传一段本人语音 → 本地提取 embedding 存下。

    声纹不出机。模型未安装时返回 503 与可操作的提示，而不是静默失败。
    embedding 提取是下一步运行时接线；接口与存储形状已就位。
    """
    if not name.strip():
        raise HTTPException(status_code=422, detail="请填姓名")
    if role not in ("owner", "guest"):
        raise HTTPException(status_code=422, detail="role 只能是 owner / guest")
    if not speaker.available():
        raise HTTPException(status_code=503, detail=speaker.error())
    # 运行时接线后：读取音频 → sherpa-onnx speaker embedding → 存 record["embedding"]。
    raise HTTPException(status_code=501, detail="声纹模型已就绪，但 embedding 提取尚未接线（A5 运行时）。")


@router.patch("/admin/api/speakers/{speaker_id}")
async def update_speaker(speaker_id: str, body: SpeakerIn):
    record = store.get("speakers", speaker_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个声纹")
    if body.role not in ("owner", "guest"):
        raise HTTPException(status_code=422, detail="role 只能是 owner / guest")
    record.update({"name": body.name.strip() or record.get("name"), "role": body.role})
    return public_speaker(store.put("speakers", speaker_id, record))


@router.delete("/admin/api/speakers/{speaker_id}")
async def delete_speaker(speaker_id: str):
    if not store.delete("speakers", speaker_id):
        raise HTTPException(status_code=404, detail="没有这个声纹")
    return {"ok": True}


# ---------------------------------------------------------------- life (B 组)


class LifeIn(BaseModel):
    config: dict[str, Any] | None = None
    event: str | None = None
    payload: dict[str, Any] | None = None
    dryRun: bool = False


@router.get("/admin/api/life")
async def get_life(stage_id: str = Query("default", alias="stage")):
    config = store.stage(stage_id)
    if config is None:
        raise HTTPException(status_code=404, detail="没有这个舞台")
    return {
        "stage": stage_id,
        "config": config.get("life") or life.default_life(),
        "state": life_engine.state(stage_id),
        "runtime": {
            "pages": life_pages(stage_id),
            "busy": life_busy(stage_id),
        },
    }


@router.patch("/admin/api/life")
async def update_life(body: LifeIn, stage_id: str = Query("default", alias="stage")):
    record = store.stage(stage_id)
    if record is None:
        raise HTTPException(status_code=404, detail="没有这个舞台")
    if body.config is not None:
        record["life"] = life.merge_life(record.get("life") or {}, body.config)
        store.put("stages", stage_id, record)
    return {
        "ok": True,
        "config": store.stage(stage_id).get("life") or life.default_life(),
        "state": life_engine.state(stage_id),
    }


@router.post("/admin/api/life/test")
async def test_life(body: LifeIn, stage_id: str = Query("default", alias="stage")):
    """Render one proactive event and run the policy, without speaking by default."""
    event = (body.event or "").strip()
    if not event:
        raise HTTPException(status_code=422, detail="event 必填")
    result = await life_engine.notify(
        stage_id,
        event,
        body.payload or {},
        force=bool((body.payload or {}).get("force")),
        dry_run=body.dryRun,
    )
    return result


@router.post("/admin/api/life/reset")
async def reset_life(stage_id: str = Query("default", alias="stage")):
    if store.stage(stage_id) is None:
        raise HTTPException(status_code=404, detail="没有这个舞台")
    return {"ok": True, "state": life_engine.reset(stage_id)}


@router.post("/v1/stage/{stage_id}/life/events")
async def stage_life_event(stage_id: str, body: LifeIn):
    """Business-side hook: a task centre calls this when a job finishes."""
    if store.stage(stage_id) is None:
        raise HTTPException(status_code=404, detail="没有这个舞台")
    if not body.event:
        raise HTTPException(status_code=422, detail="event 必填")
    return await life_engine.notify(stage_id, body.event, body.payload or {})
