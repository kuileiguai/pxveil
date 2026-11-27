"""Reads model packages into a capability description.

Three formats, and telling them apart matters: all of them can ship a file
called `model.json`, but only one of them is a LivLiv model.
  * LivLiv (`model.json` with `layers`) - expressions, mouth role on a layer
  * Cubism 3/4/5 (`model3.json`) - Expressions / Motions / Groups.LipSync
  * Cubism 2.1 (`model.json` with `model` + `.moc`) - motions, no expressions

The point of parsing is the admin console: it must show which motions and
expressions a model has, and let you map business words (smile, nod) onto them.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from pathlib import Path
from typing import Any

STANDARD_EXPRESSIONS = ["smile", "shy", "angry", "sad", "surprised", "neutral"]
STANDARD_ACTIONS = ["nod", "shake", "tilt", "hop", "shy"]

# Motion groups that are ambient loops rather than something a viewer triggers.
IDLE_GROUP = re.compile(r"idle|待機|待机|stand", re.IGNORECASE)

CUBISM_EMOTION_HINTS = {
    "smile": ["smile", "happy", "joy", "笑", "笑顔"],
    "shy": ["shy", "blush", "害羞", "照れ"],
    "angry": ["angry", "anger", "怒", "生气"],
    "sad": ["sad", "sorrow", "悲", "难过"],
    "surprised": ["surprise", "surprised", "惊", "惊讶"],
}


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _labels(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ("zh", "zh-Hans", "en", "ja"):
            if value.get(key):
                return str(value[key])
        for item in value.values():
            if item:
                return str(item)
    return ""


def parse_livliv(folder: Path) -> dict[str, Any] | None:
    data = _read_json(folder / "model.json")
    if not data or data.get("format") not in (None, "livliv-model", "livemaker-puppet"):
        return None
    # A Cubism 2 model also calls its settings `model.json`, but its body is
    # {"model": "x.moc", "textures": [...]} with no `layers`. Treating it as
    # LivLiv made the player fail later with "canvas NaN x NaN", so decide here.
    if not data.get("layers") and (data.get("model") or any(folder.glob("*.moc"))):
        return None
    layers = data.get("layers") or []
    mouth = next((layer for layer in layers if layer.get("role") == "mouth"), None)
    expressions = []
    for item in data.get("expressions") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        expressions.append({"id": item["id"], "label": _labels(item.get("label")) or item["id"]})
    return {
        "format": "livliv",
        "name": data.get("name") or folder.name,
        "canvas": data.get("canvas"),
        "expressions": expressions,
        "motions": [],
        "motionGroups": [],
        "lipsync": bool(mouth and mouth.get("frames")),
        "hasPhysics": False,
        "meta": data.get("meta") or {},
        "entry": "model.json",
    }


# Cubism 2 group names are engine-facing (`tap_body`), not viewer-facing.
CUBISM2_GROUP_HINTS = {
    "idle": ["idle", "stand", "待機"],
    "tap_body": ["tap_body", "tapbody", "body", "touch_body"],
    "flick_head": ["flick_head", "flick", "head"],
}

# Rem-style packs name motions Live2D_remu01.mtn, which says nothing to an
# operator. Group names at least carry intent, so label by group + ordinal.
CUBISM2_GROUP_LABELS = {
    "idle": "待机",
    "flick_head": "摸头",
    "tap_body": "互动",
    "sleepy": "困倦",
    "rest": "休息",
    "talk": "说话",
}


def parse_cubism2(folder: Path) -> dict[str, Any] | None:
    """Cubism 2.1: a MoePet-style model.json plus .moc / .mtn files."""
    data = _read_json(folder / "model.json")
    if not data or data.get("layers"):
        return None
    moc_name = data.get("model")
    if not moc_name:
        candidates = sorted(folder.glob("*.moc"))
        moc_name = candidates[0].name if candidates else None
    if not moc_name or not (folder / moc_name).is_file():
        return None

    groups: list[dict[str, Any]] = []
    motions = []
    for group, items in (data.get("motions") or {}).items():
        if not isinstance(items, list):
            continue
        idle = bool(IDLE_GROUP.search(group))
        groups.append({"name": group, "count": len(items), "idle": idle})
        group_label = CUBISM2_GROUP_LABELS.get(group.lower(), group)
        for index, definition in enumerate(items):
            file = str((definition or {}).get("file") or "")
            motions.append(
                {
                    "id": f"{group}#{index}",
                    "group": group,
                    "index": index,
                    "file": file,
                    "label": f"{group_label} {index + 1}" if len(items) > 1 else group_label,
                    "idle": idle,
                    "sound": str((definition or {}).get("sound") or "") or None,
                }
            )

    # Cubism 2 has no Expressions block. Some packs ship .exp.json files, but
    # Rem does not, so report none rather than inventing ids that cannot play.
    expressions = []
    for path in sorted(folder.rglob("*.exp.json")):
        name = path.name[: -len(".exp.json")]
        expressions.append({"id": name, "label": name})

    textures = data.get("textures") or []
    return {
        "format": "cubism2",
        "name": data.get("name") or folder.name,
        "canvas": None,
        "expressions": expressions,
        "motions": motions,
        "motionGroups": groups,
        # Cubism 2 has no LipSync group in the model file. The engine still
        # drives ParamMouthOpenY when the model has it, which Rem does.
        "lipsync": True,
        "lipsyncParams": ["ParamMouthOpenY"],
        "hasPhysics": bool(data.get("physics")),
        "meta": {"version": data.get("version")},
        "entry": "model.json",
        "layout": data.get("layout") or {},
        "textures": textures,
    }


def parse_cubism(folder: Path, entry: Path) -> dict[str, Any] | None:
    data = _read_json(entry)
    if not data or "FileReferences" not in data:
        return None
    refs = data.get("FileReferences") or {}
    expressions = []
    for index, item in enumerate(refs.get("Expressions") or []):
        if not isinstance(item, dict):
            continue
        name = item.get("Name") or f"exp{index}"
        expressions.append({"id": name, "label": name})

    groups: list[dict[str, Any]] = []
    motions = []
    for group, items in (refs.get("Motions") or {}).items():
        count = len(items) if isinstance(items, list) else 0
        groups.append(
            {
                "name": group,
                "count": count,
                "idle": bool(IDLE_GROUP.search(group)),
            }
        )
        for index in range(count):
            definition = items[index] if isinstance(items, list) else {}
            file = str((definition or {}).get("File") or "")
            motions.append(
                {
                    "id": f"{group}#{index}",
                    "group": group,
                    "index": index,
                    "file": file,
                    "idle": bool(IDLE_GROUP.search(group)),
                    # Cubism motion files rarely carry a readable name; the stem
                    # is the best hint and the admin can relabel it.
                    "label": Path(file).stem if file else f"{group} {index + 1}",
                }
            )

    lipsync_ids = []
    for group in data.get("Groups") or []:
        if group.get("Name") == "LipSync":
            lipsync_ids = [str(x) for x in group.get("Ids") or []]

    meta = data.get("Meta") or {}
    return {
        "format": "cubism",
        "name": meta.get("Name") or folder.name,
        "canvas": None,
        "expressions": expressions,
        "motions": motions,
        "motionGroups": groups,
        "lipsync": bool(lipsync_ids) or True,
        "lipsyncParams": lipsync_ids or ["ParamMouthOpenY"],
        "hasPhysics": bool(refs.get("Physics")),
        "meta": {"author": meta.get("Author"), "license": meta.get("License")},
        "entry": entry.name,
        # `DisplayInfo` (cdi3) is what Cubism Viewer uses for its parameter
        # list: Chinese/Japanese names and the Face/Eyes/Mouth groups. Without
        # it the admin can only show bare ids like ParamAngleX.
        "display": parse_display_info(folder, refs.get("DisplayInfo")),
    }


def parse_display_info(folder: Path, name: Any) -> dict[str, Any] | None:
    """Parameter/part names and groups from a model's cdi3 file.

    Cubism Editor writes one entry per parameter and part, plus the groups they
    belong to. The parameter *range* is not in this file (it lives in the moc3),
    so the debug panel reads min/max from the live core model instead.
    """
    if not name:
        return None
    path = (folder / str(name)).resolve()
    try:
        path.relative_to(folder.resolve())
    except ValueError:
        return None
    data = _read_json(path)
    if not data:
        return None
    groups = []
    for item in data.get("ParameterGroups") or []:
        if isinstance(item, dict) and item.get("Id"):
            groups.append(
                {
                    "id": str(item["Id"]),
                    "name": _labels(item.get("Name")) or str(item["Id"]),
                    "parent": str(item.get("GroupId") or ""),
                }
            )
    parameters = []
    for item in data.get("Parameters") or []:
        if isinstance(item, dict) and item.get("Id"):
            parameters.append(
                {
                    "id": str(item["Id"]),
                    "name": _labels(item.get("Name")) or str(item["Id"]),
                    "group": str(item.get("GroupId") or ""),
                }
            )
    parts = []
    for item in data.get("Parts") or []:
        if isinstance(item, dict) and item.get("Id"):
            parts.append(
                {
                    "id": str(item["Id"]),
                    "name": _labels(item.get("Name")) or str(item["Id"]),
                }
            )
    if not (groups or parameters or parts):
        return None
    return {"groups": groups, "parameters": parameters, "parts": parts}


def inspect(folder: Path) -> dict[str, Any] | None:
    """Reads either format; returns None when the folder is not a model."""
    if not folder.is_dir():
        return None
    livliv = parse_livliv(folder)
    if livliv:
        return livliv
    legacy = parse_cubism2(folder)
    if legacy:
        return legacy
    candidates = sorted(folder.rglob("*.model3.json")) or sorted(folder.rglob("*.model.json"))
    for entry in candidates:
        parsed = parse_cubism(folder, entry)
        if parsed:
            parsed["entry"] = str(entry.relative_to(folder)).replace("\\", "/")
            return parsed
    return None


def default_mapping(capabilities: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Business word -> this model's own id, guessed from names."""
    expressions = {item["id"]: item.get("label", "") for item in capabilities.get("expressions") or []}
    lowered = {key.lower(): key for key in expressions}
    labels = {value: key for key, value in expressions.items() if value}

    mapping: dict[str, dict[str, str]] = {"expressions": {}, "actions": {}}
    for word in STANDARD_EXPRESSIONS:
        if word == "neutral":
            mapping["expressions"][word] = ""
            continue
        hit = lowered.get(word)
        if hit is None:
            for hint in CUBISM_EMOTION_HINTS.get(word, []):
                for key, label in expressions.items():
                    if hint.lower() in key.lower() or (label and hint in label):
                        hit = key
                        break
                if hit:
                    break
        if hit is None and labels:
            for label, key in labels.items():
                if word in label.lower():
                    hit = key
                    break
        if hit:
            mapping["expressions"][word] = hit

    # Only map a business word when the model has a group that genuinely means
    # it. Mapping "nod" onto an arbitrary TapBody group (what the old hints did)
    # makes the model wave when the business asks for a nod, which reads as a
    # bug. Anything unmapped is simply not offered.
    groups = {
        item["name"].lower(): item["name"]
        for item in capabilities.get("motionGroups") or []
        if not item.get("idle")
    }
    action_hints = {
        "nod": ["nod", "head", "yes", "うなずき", "点头"],
        "shake": ["shake", "no", "deny", "摇头"],
        "tilt": ["tilt", "head_tilt", "歪头"],
        "hop": ["hop", "jump", "跳"],
        "shy": ["shy", "blush", "害羞"],
    }
    for word in STANDARD_ACTIONS:
        for hint in action_hints.get(word, []):
            hit = next((name for key, name in groups.items() if hint in key), None)
            if hit:
                mapping["actions"][word] = hit
                break
    return mapping


def install_zip(zip_path: Path, characters: Path, model_id: str) -> Path:
    """Extracts a model package into assets/characters/<id>/, refusing escapes."""
    target = characters / model_id
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        names = [n for n in archive.namelist() if not n.endswith("/")]
        if not names:
            raise ValueError("压缩包是空的")
        if len(names) > 4096:
            raise ValueError("压缩包文件太多")
        depth = min((n.count("/") for n in names), default=0)
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in name.split("/"):
                raise ValueError(f"压缩包里有非法路径：{name}")
            parts = name.split("/")
            relative = "/".join(parts[depth:]) if depth and len(parts) > depth else name
            if not relative:
                continue
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, destination.open("wb") as sink:
                shutil.copyfileobj(source, sink)
    return target
