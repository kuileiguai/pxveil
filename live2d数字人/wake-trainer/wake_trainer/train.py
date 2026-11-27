"""Fine-tune the KWS zipformer with icefall, then export ONNX.

This module is a thin, honest wrapper: it does not reimplement training. It
fetches the same recipe the upstream project uses, feeds it the manifests from
the previous stage, and runs the same command line as
`egs/wenetspeech/KWS/run.sh` — with `--use-mux 0`, because we do not have (and
do not need) the full WenetSpeech corpus. Upstream's own results show that
fine-tuning on the target word alone beats mixing in the generic set.

Every step is resumable: the checkpoint download, the icefall clone, and the
training output all live on disk.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tarfile
import time
import urllib.request
from pathlib import Path

from .jobs import Cancelled, Job

CHECKPOINT_URL = (
    "https://github.com/pkufool/keyword-spotting-models/releases/download/"
    "v0.11/icefall-kws-zipformer-wenetspeech-20240219.tar.gz"
)
ICEFALL_URL = "https://github.com/k2-fsa/icefall.git"
RECIPE = Path("egs/wenetspeech/KWS")

# Architecture of the 3.3M model we are fine-tuning. Copying these into the
# command instead of relying on defaults is what makes `--finetune-ckpt` load:
# the checkpoint's tensors only fit this shape.
MODEL_ARGS = [
    "--decoder-dim", "320",
    "--joiner-dim", "320",
    "--num-encoder-layers", "1,1,1,1,1,1",
    "--feedforward-dim", "192,192,192,192,192,192",
    "--encoder-dim", "128,128,128,128,128,128",
    "--encoder-unmasked-dim", "128,128,128,128,128,128",
]


class TrainError(RuntimeError):
    pass


# ---------------------------------------------------------------- environment

def _download(url: str, target: Path, job: Job) -> Path:
    if target.is_file() and target.stat().st_size > 0:
        job.log(f"已存在：{target.name}")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    last: Exception | None = None
    for attempt in range(3):
        try:
            job.log(f"下载 {url}（第 {attempt + 1} 次）")
            with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as sink:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                next_report = 0
                while True:
                    job.check_cancel()
                    block = response.read(1 << 20)
                    if not block:
                        break
                    sink.write(block)
                    done += len(block)
                    if total and done / total >= next_report:
                        job.progress("train", int(done), total, f"下载 {target.name}")
                        next_report += 0.1
            os.replace(partial, target)
            return target
        except Exception as error:  # noqa: BLE001
            last = error
            partial.unlink(missing_ok=True)
            time.sleep(2)
    raise TrainError(f"下载失败：{url}（{last}）")


def ensure_icefall(job: Job) -> Path:
    configured = job.option("icefall_dir")
    if configured:
        root = Path(configured).expanduser()
        if not (root / RECIPE / "zipformer" / "finetune.py").is_file():
            raise TrainError(f"{root} 里没有 {RECIPE}/zipformer/finetune.py")
        return root
    root = job.path("icefall")
    if (root / RECIPE / "zipformer" / "finetune.py").is_file():
        return root
    git = shutil.which("git")
    if not git:
        raise TrainError("需要 git 来克隆 icefall；或用 --icefall-dir 指向已有副本")
    job.log("克隆 icefall（--depth 1）")
    result = subprocess.run(
        [git, "clone", "--depth", "1", ICEFALL_URL, str(root)],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise TrainError(f"克隆 icefall 失败：{result.stderr[-400:]}")
    return root


def ensure_checkpoint(job: Job) -> dict:
    """Return {checkpoint: Path, lang_dir: Path}."""
    configured = job.option("checkpoint")
    root = job.path("base")
    if configured:
        path = Path(configured).expanduser()
        if path.suffix in {".tar", ".gz", ".bz2", ".xz"} or path.name.endswith(".tar.gz"):
            _extract(path, root)
        elif path.suffix == ".pt":
            return {"checkpoint": path, "lang_dir": _lang_dir(job, path.parent)}
        else:
            raise TrainError(f"看不懂的 checkpoint：{path}")
    else:
        archive = _download(CHECKPOINT_URL, root / "base.tar.gz", job)
        marker = root / ".extracted"
        if not marker.is_file():
            _extract(archive, root)
            marker.write_text("ok", encoding="utf-8")

    weights = sorted(root.rglob("pretrained.pt"))
    if not weights:
        weights = sorted(root.rglob("*.pt"))
    if not weights:
        raise TrainError("checkpoint 包里没有 .pt 权重")
    checkpoint = weights[0]
    return {"checkpoint": checkpoint, "lang_dir": _lang_dir(job, checkpoint.parent)}


def _extract(archive: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as handle:
        # `filter="data"` rejects absolute paths and device files.
        handle.extractall(target, filter="data")


def _lang_dir(job: Job, search_root: Path) -> Path:
    candidates = sorted(search_root.rglob("tokens.txt"))
    preferred = [path for path in candidates if "lang" in path.parent.name.lower()]
    for path in preferred + candidates:
        if path.parent.is_dir():
            return path.parent
    # Last resort: the sherpa-onnx model already deployed has the same tokens;
    # the token set is the model's vocabulary and does not change when we
    # fine-tune, so reusing it is correct rather than merely convenient.
    fallback = job.option("tokens")
    if fallback and Path(fallback).is_file():
        return Path(fallback).parent
    raise TrainError("找不到 tokens.txt（lang 目录）；用 --tokens 指定")


# ------------------------------------------------------------------- running

def _stream(command: list[str], cwd: Path, env: dict[str, str], job: Job, label: str) -> int:
    job.log(f"{label}：{' '.join(command)}")
    log_path = job.path(f"{label}.log")
    with log_path.open("a", encoding="utf-8") as sink:
        process = subprocess.Popen(
            command, cwd=str(cwd), env=env, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1,
        )
        assert process.stdout is not None
        for line in process.stdout:
            sink.write(line)
            sink.flush()
            if job.cancelled:
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                raise Cancelled()
        return process.wait()


def _env(icefall: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(icefall) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")
    return env


def finetune_command(job: Job, checkpoint: Path, lang_dir: Path, icefall: Path) -> list[str]:
    exp = job.path("exp_finetune")
    epochs = int(job.option("epochs", 10))
    command = [
        _python(), "zipformer/finetune.py",
        "--world-size", "1",
        "--num-epochs", str(epochs),
        "--start-epoch", "1",
        "--exp-dir", str(exp),
        "--lang-dir", str(lang_dir),
        "--pinyin-type", "partial_with_tone",
        "--use-mux", "0",
        "--causal", "1",
        "--manifest-dir", str(job.path("manifests")),
        "--base-lr", str(job.option("base_lr", 0.0005)),
        "--lr-epochs", str(job.option("lr_epochs", 100)),
        "--lr-batches", str(job.option("lr_batches", 100000)),
        "--finetune-ckpt", str(checkpoint),
        "--max-duration", str(job.option("max_duration", 500)),
        *MODEL_ARGS,
    ]
    if job.option("fp16", True):
        command += ["--use-fp16", "1"]
    return command


def _python() -> str:
    import sys

    return sys.executable


def _planned_paths(job: Job) -> tuple[Path, Path, Path]:
    """Where icefall, the checkpoint and the lang dir will be, without fetching.

    `--dry-run` is used to inspect the command on a machine that may not have
    network access (or the 1 GB checkpoint). Cloning and downloading just to
    print a command line defeats the point.
    """
    icefall = Path(job.option("icefall_dir") or job.path("icefall")).expanduser()
    configured = job.option("checkpoint")
    if configured:
        path = Path(configured).expanduser()
        checkpoint = path if path.suffix == ".pt" else job.path("base/pretrained.pt")
    else:
        checkpoint = job.path("base/pretrained.pt")
    tokens = job.option("tokens")
    lang_dir = Path(tokens).expanduser().parent if tokens else job.path("base/lang")
    return icefall, checkpoint, lang_dir


def run_train(job: Job) -> dict:
    if job.option("dry_run"):
        icefall, checkpoint, lang_dir = _planned_paths(job)
        command = finetune_command(job, checkpoint, lang_dir, icefall)
        job.path("exp_finetune").mkdir(parents=True, exist_ok=True)
        job.log("dry-run：只写命令，不下载 checkpoint、不克隆 icefall")
        job.path("train.command.txt").write_text(" ".join(command), encoding="utf-8")
        return {"dry_run": True, "command": command}

    icefall = ensure_icefall(job)
    base = ensure_checkpoint(job)
    command = finetune_command(job, base["checkpoint"], base["lang_dir"], icefall)
    job.path("exp_finetune").mkdir(parents=True, exist_ok=True)
    try:
        code = _stream(command, icefall / RECIPE, _env(icefall), job, "train")
    except Cancelled:
        raise
    if code != 0:
        tail = job.path("train.log").read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
        raise TrainError("训练失败：\n" + "\n".join(tail))
    job.log("训练完成")
    return {"exp_dir": str(job.path("exp_finetune"))}


# --------------------------------------------------------------------- export

def _latest_epoch(exp: Path) -> int:
    epochs = []
    for path in exp.glob("epoch-*.pt"):
        match = re.match(r"epoch-(\d+)", path.name)
        if match:
            epochs.append(int(match.group(1)))
    return max(epochs) if epochs else 1


def export_command(job: Job, lang_dir: Path, icefall: Path, epoch: int, avg: int) -> list[str]:
    return [
        _python(), "zipformer/export-onnx-streaming.py",
        "--exp-dir", str(job.path("exp_finetune")),
        "--tokens", str(lang_dir / "tokens.txt"),
        "--epoch", str(epoch),
        "--avg", str(avg),
        "--chunk-size", str(job.option("chunk_size", 16)),
        "--left-context-frames", str(job.option("left_context_frames", 64)),
        "--causal", "1",
        *MODEL_ARGS,
    ]


def run_export(job: Job) -> dict:
    exp = job.path("exp_finetune")
    if not exp.is_dir() or not any(exp.glob("*.pt")):
        raise TrainError("没有训练产物；先跑 train 阶段")
    epoch = int(job.option("export_epoch") or _latest_epoch(exp))
    avg = int(job.option("export_avg", 2))
    if job.option("dry_run"):
        icefall, _checkpoint, lang_dir = _planned_paths(job)
        try:
            lang_dir = _lang_dir(job, job.path("base"))
        except TrainError:
            pass
        command = export_command(job, lang_dir, icefall, epoch, avg)
        job.path("export.command.txt").write_text(" ".join(command), encoding="utf-8")
        return {"dry_run": True, "command": command}

    icefall = ensure_icefall(job)
    base = ensure_checkpoint(job)
    command = export_command(job, base["lang_dir"], icefall, epoch, avg)
    code = _stream(command, icefall / RECIPE, _env(icefall), job, "export")
    if code != 0:
        raise TrainError("导出 ONNX 失败，见 export.log")

    out = job.ensure("export")
    copied: list[str] = []
    for kind in ("encoder", "decoder", "joiner"):
        candidates = sorted(exp.glob(f"{kind}-epoch-{epoch}-avg-{avg}-*.onnx"))
        if not candidates:
            candidates = sorted(exp.glob(f"{kind}-*.onnx"))
        if not candidates:
            raise TrainError(f"导出后找不到 {kind} 的 onnx")
        shutil.copy2(candidates[-1], out / candidates[-1].name)
        copied.append(candidates[-1].name)
    shutil.copy2(base["lang_dir"] / "tokens.txt", out / "tokens.txt")
    info = {"epoch": epoch, "avg": avg, "files": copied}
    (job.path("export") / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    job.log(f"export：epoch {epoch} avg {avg} → {', '.join(copied)}")
    return info