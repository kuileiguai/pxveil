"""Compose the one document a reviewer actually reads.

Everything here is derived from files the pipeline already wrote, so a report
can be regenerated at any time without re-running anything.
"""

from __future__ import annotations

import json
from pathlib import Path

from .jobs import Job
from .package import MODEL_DIR_NAME


def _load(path: Path, default=None):
    if not path.is_file():
        return default if default is not None else {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _table(rows: list[dict], columns: list[tuple[str, str, str]]) -> str:
    if not rows:
        return "（无数据）\n"
    header = "| " + " | ".join(title for _, title, _ in columns) + " |"
    rule = "|" + "|".join("---" for _ in columns) + "|"
    lines = [header, rule]
    for row in rows:
        cells = []
        for key, _title, fmt in columns:
            value = row.get(key, "")
            try:
                cells.append(fmt.format(value) if fmt else str(value))
            except (ValueError, TypeError):
                cells.append(str(value))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _verdict(job: Job, assess: dict, evaluation: dict) -> list[str]:
    lines: list[str] = []
    if assess.get("verdict") and assess["verdict"] != "ok":
        lines.append(
            f"- 数据体检：**{assess['verdict']}** — "
            + "；".join(reason.rstrip("。") for reason in (assess.get("reasons") or []))
        )
    chosen = (evaluation.get("finetuned") or evaluation.get("base") or {}).get("recommended") or {}
    if chosen:
        lines.append(
            f"- 推荐配置：score **{chosen.get('score')}** / threshold **{chosen.get('threshold')}**，"
            f"holdout 召回 **{chosen.get('recall', 0):.1%}**，"
            f"误唤醒 **{chosen.get('false_per_hour', 0)} 次/小时**"
        )
        if not chosen.get("met_budget", True):
            lines.append(
                "- 没有任何配置把误唤醒压到预算内；上线前需要更多负样本，或换更长的唤醒词。"
            )
        if float(chosen.get("recall") or 0) < 0.9:
            lines.append("- 召回低于 90%：优先补**多个新说话人**的录音，而不是把同一个人的录音录更多。")
    return lines


def write(job: Job) -> Path:
    assessment = _load(job.path("assess.json"))
    split = _load(job.path("split.json"))
    manifests = _load(job.path("manifests/info.json"))
    augmented = _load(job.path("augmented.json"))
    evaluation = _load(job.path("report/eval.json"))
    package = _load(job.path("package") / MODEL_DIR_NAME / "TRAINER.json") if (job.path("package") / MODEL_DIR_NAME).is_dir() else {}

    lines: list[str] = [
        f"# 唤醒词训练报告：{job.state.get('wake_word', '')}",
        "",
        f"任务 `{job.state.get('id')}` · 创建于 {job.state.get('created')} · 状态 {job.state.get('status')}",
        "",
        "## 结论",
        "",
    ]
    verdict = _verdict(job, assessment, evaluation)
    lines += verdict or ["- 还没有评测结果，先跑 evaluate 阶段。"]
    lines += ["", "## 数据", ""]

    if assessment:
        durations = assessment.get("durations") or {}
        lines += [
            f"- 正样本：{assessment.get('clips')} 条 / {assessment.get('speakers')} 个说话人"
            f"（时长 {durations.get('min')}–{durations.get('max')} 秒，中位 {durations.get('p50')} 秒）",
            f"- 负样本：{assessment.get('negatives', {}).get('clips')} 条，"
            f"{assessment.get('negatives', {}).get('seconds', 0) / 60:.1f} 分钟",
            f"- 建议补充：TTS 正样本 {assessment.get('recommended', {}).get('tts_positive_clips')} 条，"
            f"负样本 {assessment.get('recommended', {}).get('negative_hours')} 小时",
        ]
    if split:
        lines.append(
            f"- 切分：训练 {len(split.get('train', []))} 条 · holdout {len(split.get('dev', []))} 条"
            f" · 丢弃 {len(split.get('rejected', []))} 条"
        )
        for warning in split.get("warnings") or []:
            lines.append(f"- ⚠️ {warning}")
    if manifests:
        lines.append(
            f"- 训练集总时长 {manifests.get('train_seconds', 0) / 60:.1f} 分钟，"
            f"其中负样本 {manifests.get('negative_seconds', 0) / 60:.1f} 分钟"
        )
    if augmented.get("config"):
        config = augmented["config"]
        lines.append(
            f"- 增强：每条正样本 {config.get('per_clip')} 个变体"
            f"（rubberband={'可用' if config.get('rubberband') else '缺失，已降级'}，"
            f"噪声 {config.get('noise_files')} 个，混响 {config.get('rir_files')} 个）"
        )
    lines.append("")

    if evaluation:
        lines += ["## 评测", ""]
        for key in ("finetuned", "base"):
            model = evaluation.get(key)
            if not model:
                continue
            title = "微调后" if key == "finetuned" else "基座模型（对照）"
            negatives = model.get("negatives") or {}
            basis = "近音词（偏悲观估计）" if negatives.get("fa_basis") == "near_miss" else "普通语句语音"
            lines += [
                f"### {title}",
                "",
                f"holdout：{model['positives']['count']} 条 / {model['positives']['seconds']:.0f} 秒；"
                f"负样本：{negatives.get('count')} 条 / {negatives.get('seconds', 0) / 60:.1f} 分钟"
                f"（误唤醒基于{basis}）",
                "",
            ]
            has_near_miss = any("near_miss_rate" in row for row in model["configs"])
            columns = [
                ("score", "score", "{}"),
                ("threshold", "threshold", "{}"),
                ("recall", "召回", "{:.1%}"),
                ("false_per_hour", "误唤醒/小时", "{}"),
            ]
            if has_near_miss:
                columns.append(("near_miss_rate", "近音词触发", "{:.1%}"))
            lines += [_table(model["configs"], columns)]
            if float(negatives.get("seconds") or 0) < 600:
                lines += [
                    f"⚠️ 负样本只有 {float(negatives.get('seconds') or 0) / 60:.1f} 分钟，"
                    "误唤醒率是按这个比例外推的；建议至少 10 分钟真实环境录音再下结论。",
                    "",
                ]
            near_miss = model.get("near_miss") or {}
            if near_miss.get("count"):
                lines += [
                    f"近音词（如「妮好小哈」）单独统计：{near_miss['count']} 条 / "
                    f"{near_miss['seconds']:.0f} 秒。这类样本只用于训练判别边界，"
                    "不计入误唤醒率。",
                    "",
                ]
            recommended = model.get("recommended") or {}
            if recommended:
                lines += [
                    f"推荐：score {recommended.get('score')} / threshold "
                    f"{recommended.get('threshold')}"
                    f"（预算 {recommended.get('budget')} 次/小时，"
                    f"{'满足' if recommended.get('met_budget') else '未能满足'}）",
                    "",
                ]

    if package:
        lines += ["## 交付物", "", f"- 模型目录：`{package.get('dir')}`"]
        keywords = package.get("keywords") or {}
        lines.append(
            f"- 关键词参数：score {keywords.get('score')} / threshold {keywords.get('threshold')}"
        )
        if package.get("install"):
            lines.append(f"- 已安装到：`{package['install'].get('installed')}`")
            if package["install"].get("backup"):
                lines.append(f"- 旧模型备份：`{package['install']['backup']}`")
        lines += [
            "",
            "替换模型后需要重新打包浏览器资源：",
            "",
            "```bash",
            "python tools/build_wake.py --force",
            "```",
            "",
        ]

    logs = job.tail(10)
    if logs:
        lines += ["## 最近日志", "", "```", *logs, "```", ""]

    target = job.path("report") / "report.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    (job.path("report") / "report.json").write_text(
        json.dumps(
            {
                "job": job.summary(),
                "assess": assessment,
                "split": {k: (len(v) if isinstance(v, list) else v) for k, v in split.items()},
                "manifests": manifests,
                "eval": evaluation,
                "package": package,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return target