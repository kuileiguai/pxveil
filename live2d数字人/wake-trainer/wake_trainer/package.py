"""Turn the exported ONNX into something the product can drop in.

The deployed runtime (sherpa-onnx on the server, the same weights in the
browser WASM bundle) selects files by glob: `encoder-*.int8.onnx` first, then
`encoder-*.onnx`. So the naming here is not cosmetic — it decides which weights
actually load. Int8 quantization keeps the browser bundle at ~5 MB instead of
~15 MB.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from .audio import keywords_line, vocabulary, word_tokens
from .jobs import Job

MODEL_DIR_NAME = "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"


def _quantize(source: Path, target: Path) -> tuple[bool, str]:
    try:
        from onnxruntime.quantization import QuantType, quantize_dynamic
    except Exception as error:  # noqa: BLE001
        return False, f"onnxruntime 不可用，无法量化：{error}（pip install onnxruntime onnx）"
    try:
        quantize_dynamic(str(source), str(target), weight_type=QuantType.QInt8)
        return True, ""
    except Exception as error:  # noqa: BLE001
        # onnx's shape inference writes `<name>-inferred.onnx` through a C++
        # path that cannot represent non-ASCII characters, so a workspace like
        # `F:\...\数字人\wake` fails with a confusing FileNotFoundError. Redo the
        # work in a temp directory whose path is plain ASCII.
        return _quantize_in_temp(source, target, str(error))


def _quantize_in_temp(source: Path, target: Path, first_error: str) -> tuple[bool, str]:
    import tempfile

    from onnxruntime.quantization import QuantType, quantize_dynamic

    try:
        with tempfile.TemporaryDirectory() as folder:
            scratch = Path(folder)
            if not str(scratch).isascii():
                return False, first_error
            staged = scratch / "model.onnx"
            shutil.copy2(source, staged)
            produced = scratch / "model.int8.onnx"
            quantize_dynamic(str(staged), str(produced), weight_type=QuantType.QInt8)
            shutil.copy2(produced, target)
        return True, ""
    except Exception as error:  # noqa: BLE001
        return False, f"{first_error}；改用 ASCII 临时目录重试仍失败：{error}"


def _int8_name(path: Path) -> Path:
    """encoder-epoch-10-... .onnx → ... .int8.onnx (what the loader globs for)."""
    if ".int8" in path.name:
        return path
    return path.with_name(path.stem + ".int8.onnx")


def _epoch_sets(export: Path) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for source in export.glob("*.onnx"):
        match = re.match(r"(?:encoder|decoder|joiner)-epoch-(\d+)-avg-(\d+)", source.name)
        if match:
            found.add((match.group(1), match.group(2)))
    return found


def build(job: Job) -> dict:
    export = job.path("export")
    if not export.is_dir() or not any(export.glob("*.onnx")):
        raise FileNotFoundError("没有 export 产物；先跑 export 阶段")
    sets = _epoch_sets(export)
    if len(sets) > 1:
        raise ValueError(
            "export 目录里有多套模型（"
            + "、".join(f"epoch {epoch} avg {avg}" for epoch, avg in sorted(sets))
            + "），打包进去后部署时会随机挑一套。清空 export/ 后重跑 export 阶段。"
        )
    target = job.path("package") / MODEL_DIR_NAME
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)

    quantize = bool(job.option("int8", True))
    produced: list[str] = []
    skipped: list[str] = []
    for source in sorted(export.glob("*.onnx")):
        if ".int8" in source.name:
            # Already quantised (an older export, or a resume). Quantising an
            # int8 graph again produces nothing usable.
            shutil.copy2(source, target / source.name)
            produced.append(source.name)
            continue
        if quantize:
            destination = _int8_name(target / source.name)
            ok, error = _quantize(source, destination)
            if ok:
                produced.append(destination.name)
                continue
            skipped.append(f"{source.name}: {error}")
        shutil.copy2(source, target / source.name)
        produced.append(source.name)

    tokens = export / "tokens.txt"
    if not tokens.is_file():
        raise FileNotFoundError("export 目录里没有 tokens.txt")
    shutil.copy2(tokens, target / "tokens.txt")

    word = job.state["wake_word"]
    parts = word_tokens(word, vocabulary(tokens))
    if not parts:
        raise ValueError(f"唤醒词「{word}」有字不在词表里，打包出来的模型不可能命中")
    score = float(job.option("keywords_score", 1.5))
    threshold = float(job.option("keywords_threshold", 0.25))
    keywords = target / "keywords.generated.txt"
    keywords.write_text(keywords_line(word, parts, score, threshold) + "\n", encoding="utf-8")

    eval_path = job.path("report/eval.json")
    recommended = {}
    if eval_path.is_file():
        data = json.loads(eval_path.read_text(encoding="utf-8"))
        chosen = data.get("finetuned") or data.get("base") or {}
        recommended = chosen.get("recommended") or {}
    if recommended:
        # The evaluation already picked a pair; the keywords file should carry
        # it rather than a default nobody tuned.
        keywords.write_text(
            keywords_line(word, parts, recommended["score"], recommended["threshold"]) + "\n",
            encoding="utf-8",
        )

    info = {
        "wake_word": word,
        "parts": parts,
        "files": produced,
        "quantized": bool(produced) and all(".int8.onnx" in name for name in produced),
        "skipped": skipped,
        "keywords": {"score": recommended.get("score", score),
                     "threshold": recommended.get("threshold", threshold)},
        "dir": str(target),
    }
    (target / "TRAINER.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    (target / "README.txt").write_text(
        f"用 wake-trainer 微调的唤醒词模型：{word}\n"
        f"评分：{json.dumps(info['keywords'], ensure_ascii=False)}\n"
        "替换后需要重跑 tools/build_wake.py --force 重新打包浏览器资源。\n",
        encoding="utf-8",
    )
    job.log(f"package：{len(produced)} 个文件 → {target}")
    if skipped:
        job.log(f"package：量化跳过（{skipped[0]}）")
    return info


def install(job: Job, avatar_chat: Path, *, force: bool = False) -> dict:
    """Copy into `avatar-chat/var/models/<name>/`, keeping the old copy as .bak."""
    source = job.path("package") / MODEL_DIR_NAME
    if not source.is_dir():
        raise FileNotFoundError("先跑 package 阶段")
    models = Path(avatar_chat).expanduser() / "var" / "models"
    target = models / MODEL_DIR_NAME
    backup = None
    if target.exists():
        if not force:
            raise FileExistsError(
                f"{target} 已存在。确认要替换请加 --force（旧目录会先备份）。"
            )
        backup = target.with_name(f"{target.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        target.rename(backup)
    target.mkdir(parents=True, exist_ok=True)
    for path in source.iterdir():
        if path.is_file():
            shutil.copy2(path, target / path.name)
    job.log(f"install：已写入 {target}" + (f"，旧模型备份在 {backup}" if backup else ""))
    return {"installed": str(target), "backup": str(backup) if backup else None}


def run(job: Job) -> dict:
    info = build(job)
    configured = job.option("install_to")
    if configured:
        info["install"] = install(job, Path(configured), force=bool(job.option("install_force")))
    return info