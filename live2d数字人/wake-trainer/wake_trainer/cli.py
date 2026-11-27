"""Command line interface.

    python -m wake_trainer run --text 你好小哈 --zip wake.zip
    python -m wake_trainer status work/<job>
    python -m wake_trainer report work/<job>
    python -m wake_trainer artifacts work/<job>
    python -m wake_trainer doctor
    python -m wake_trainer serve --port 8090
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

from . import STAGES, __version__
from .jobs import Job
from .pipeline import parse_stages, run as run_pipeline


def _add_run(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--text", required=True, help="唤醒词，如 你好小哈")
    parser.add_argument("--zip", dest="audio", required=True, help="录音压缩包或目录")
    parser.add_argument("--workdir", default="work", help="任务根目录（默认 ./work）")
    parser.add_argument("--stages", default=None, help="只跑这些阶段，逗号分隔；默认全部")
    parser.add_argument("--skip-train", action="store_true", help="不训练，只做数据与评测")
    parser.add_argument("--force", action="store_true", help="重跑已完成的阶段")
    parser.add_argument("--seed", type=int, default=13)

    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--augment-per-clip", type=int, default=2)
    parser.add_argument("--tts-negatives", type=int, default=600)
    parser.add_argument("--max-tts-positives", type=int, default=600)
    parser.add_argument("--workers", type=int, default=0, help="ffmpeg 并发数（默认按 CPU 核数）")

    parser.add_argument("--icefall-dir", default=None, help="已有 icefall 副本，不克隆")
    parser.add_argument("--checkpoint", default=None, help="本地 .pt 或基座 tar.gz")
    parser.add_argument("--tokens", default=None, help="lang 目录下的 tokens.txt（兜底）")
    parser.add_argument("--dry-run", action="store_true", help="只写训练命令，不执行")

    parser.add_argument("--base-model", default=None, help="评测用的基座 sherpa-onnx 模型目录")
    parser.add_argument("--eval-negative-seconds", type=float, default=600)
    parser.add_argument("--eval-near-miss-clips", type=int, default=120,
                        help="近音词负样本的评测条数（不计入误唤醒率）")
    parser.add_argument("--score-grid", default="1.5,2.0,2.5")
    parser.add_argument("--threshold-grid", default="0.2,0.3,0.4")

    parser.add_argument("--install", dest="install_to", default=None,
                        help="avatar-chat 仓库路径；完成后安装模型")
    parser.add_argument("--install-force", action="store_true")
    parser.add_argument("--no-int8", action="store_true")


def _options(args: argparse.Namespace) -> dict:
    scores = [float(value) for value in args.score_grid.split(",") if value.strip()]
    thresholds = [float(value) for value in args.threshold_grid.split(",") if value.strip()]
    options = {
        "wake_word": args.text,
        "audio": str(Path(args.audio).expanduser().resolve()),
        "seed": args.seed,
        "epochs": args.epochs,
        "augment_per_clip": args.augment_per_clip,
        "tts_negatives": args.tts_negatives,
        "max_tts_positives": args.max_tts_positives,
        "icefall_dir": args.icefall_dir,
        "checkpoint": args.checkpoint,
        "tokens": args.tokens,
        "dry_run": args.dry_run,
        "base_model": args.base_model,
        "eval_negative_seconds": args.eval_negative_seconds,
        "eval_near_miss_clips": args.eval_near_miss_clips,
        "score_grid": scores,
        "threshold_grid": thresholds,
        "int8": not args.no_int8,
        "install_to": args.install_to,
        "install_force": args.install_force,
    }
    if args.workers > 0:
        options["workers"] = args.workers
    return options


def _print_summary(job: Job) -> None:
    state = job.state
    print(f"任务：{state['id']}  状态：{state['status']}")
    counts = state.get("counts") or {}
    if counts:
        print("数据：" + " · ".join(f"{key} {value}" for key, value in counts.items()))
    if state.get("error"):
        print(f"错误：{state['error']}")
    report = job.path("report/report.md")
    if report.is_file():
        print(f"报告：{report}")
    package = job.path("package")
    if package.is_dir() and any(package.iterdir()):
        print(f"模型：{package}")
    tail = job.tail(12)
    if tail:
        print("\n最近日志：")
        for line in tail:
            print("  " + line)


def cmd_run(args: argparse.Namespace) -> int:
    stages = parse_stages(args.stages)
    if args.skip_train:
        stages = [stage for stage in (stages or STAGES) if stage not in {"train", "export"}]
    workdir = Path(args.workdir).expanduser()
    job = Job.create(workdir, _options(args))
    print(f"任务目录：{job.root}")
    try:
        run_pipeline(job, stages, force=args.force)
    except Exception:  # noqa: BLE001 - already recorded on the job
        _print_summary(job)
        return 1
    _print_summary(job)
    return 0 if job.state["status"] == "done" else 2


def cmd_status(args: argparse.Namespace) -> int:
    job = Job.load(Path(args.job))
    print(json.dumps(job.summary(), ensure_ascii=False, indent=2))
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    """Continue an existing job, optionally only some stages.

    This is what makes the pipeline resumable from the command line: a crash at
    epoch 7 costs the training run, not the data preparation before it.
    """
    stages = parse_stages(args.stages)
    job = Job.load(Path(args.job))
    if (job.root / "cancel.flag").exists():
        (job.root / "cancel.flag").unlink()
        job.log("清除取消标记，继续执行")
    if args.set_option:
        for item in args.set_option:
            key, _, value = item.partition("=")
            if key:
                job.state["options"][key] = value
        job.save()
    try:
        run_pipeline(job, stages, force=args.force)
    except Exception:  # noqa: BLE001
        _print_summary(job)
        return 1
    _print_summary(job)
    return 0 if job.state["status"] == "done" else 2


def cmd_report(args: argparse.Namespace) -> int:
    from .report import write

    job = Job.load(Path(args.job))
    path = write(job)
    print(path.read_text(encoding="utf-8"))
    return 0


def cmd_artifacts(args: argparse.Namespace) -> int:
    job = Job.load(Path(args.job))
    target = Path(args.output) if args.output else job.path("artifacts.zip")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder in ("package", "report"):
            root = job.path(folder)
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(job.root))
    print(target)
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    import importlib
    import shutil

    print(f"wake-trainer {__version__}  Python {sys.version.split()[0]}")
    ok = True
    for tool in ("ffmpeg", "ffprobe", "git"):
        path = shutil.which(tool)
        print(f"  {tool:8} {path or '缺失'}")
        ok = ok and bool(path)
    for module, note in (
        ("numpy", "必需"), ("sherpa_onnx", "必需"), ("pypinyin", "必需"),
        ("edge_tts", "必需（自动生成负样本）"), ("fastapi", "必需（serve 命令）"),
        ("onnxruntime", "必需（int8 量化打包）"), ("onnx", "必需（int8 量化打包）"),
        ("lhotse", "训练需要"), ("torch", "训练需要"), ("k2", "训练需要"),
    ):
        required = note.startswith("必需")
        try:
            importlib.import_module(module)
            print(f"  {module:12} 已安装")
        except Exception:
            print(f"  {module:12} 未安装（{note}）")
            ok = ok and not required
    try:
        import torch

        print(f"  CUDA         {'可用：' + torch.cuda.get_device_name(0) if torch.cuda.is_available() else '不可用（用 CPU 训会很慢）'}")
    except Exception:
        pass
    return 0 if ok else 1


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .api import create_app

    app = create_app(Path(args.workdir).expanduser())
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wake_trainer", description="唤醒词训练服务")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="提交一个训练任务")
    _add_run(run_parser)
    run_parser.set_defaults(func=cmd_run)

    status = sub.add_parser("status", help="查看任务状态")
    status.add_argument("job")
    status.set_defaults(func=cmd_status)

    resume = sub.add_parser("resume", help="从某个阶段继续跑已有任务")
    resume.add_argument("job")
    resume.add_argument("--stages", default=None)
    resume.add_argument("--force", action="store_true")
    resume.add_argument("--set", dest="set_option", action="append", default=[],
                        help="覆盖选项，如 --set epochs=5")
    resume.set_defaults(func=cmd_resume)

    report = sub.add_parser("report", help="重新生成并打印报告")
    report.add_argument("job")
    report.set_defaults(func=cmd_report)

    artifacts = sub.add_parser("artifacts", help="打包模型与报告")
    artifacts.add_argument("job")
    artifacts.add_argument("-o", "--output", default=None)
    artifacts.set_defaults(func=cmd_artifacts)

    doctor = sub.add_parser("doctor", help="检查依赖")
    doctor.set_defaults(func=cmd_doctor)

    serve = sub.add_parser("serve", help="启动 HTTP 服务")
    serve.add_argument("--workdir", default="work")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8090)
    serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    return args.func(args)