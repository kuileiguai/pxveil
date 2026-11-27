"""Run stages in order, skipping the ones already done.

A stage is only marked complete after its function returns without raising, so
a crash or a cancel leaves the marker absent and the next run resumes there.
"""

from __future__ import annotations

from . import STAGES
from .jobs import Cancelled, Job


def _registry():
    from .assess import assess
    from .augment import run as augment
    from .evaluate import run as evaluate
    from .ingest import ingest
    from .manifests import run as manifests
    from .negatives import run as negatives
    from .package import run as package
    from .train import run_export, run_train
    from .validate import validate

    return {
        "ingest": ingest,
        "assess": assess,
        "validate": validate,
        "negatives": negatives,
        "augment": augment,
        "manifests": manifests,
        "train": run_train,
        "export": run_export,
        "evaluate": evaluate,
        "package": package,
    }


def parse_stages(value: str | None) -> list[str] | None:
    if not value or value.strip().lower() in {"all", "*"}:
        return None
    wanted = [part.strip() for part in value.replace(" ", ",").split(",") if part.strip()]
    unknown = [name for name in wanted if name not in STAGES]
    if unknown:
        raise ValueError(f"未知阶段：{', '.join(unknown)}；可选：{', '.join(STAGES)}")
    return wanted


def run(job: Job, stages: list[str] | None = None, *, force: bool = False) -> Job:
    registry = _registry()
    selected = stages or list(STAGES)
    job.set_status("running")
    try:
        for stage in STAGES:
            if stage not in selected:
                continue
            if job.done(stage) and not force:
                job.log(f"跳过已完成阶段：{stage}")
                continue
            job.check_cancel()
            job.log(f"开始阶段：{stage}")
            job.state["stage"] = stage
            job.save()
            registry[stage](job)
            job.mark_done(stage)
        # Status first: the report prints it, and a report that says "running"
        # on a job the operator just watched finish reads like a bug.
        job.set_status("done")
        if job.done("evaluate") or job.done("package"):
            from .report import write as write_report

            path = write_report(job)
            job.log(f"报告：{path}")
    except Cancelled:
        job.set_status("cancelled")
        job.log("任务已取消")
        return job
    except Exception as error:  # noqa: BLE001 - the message is for the operator
        job.set_status("failed", f"{type(error).__name__}: {error}")
        job.log(f"失败：{type(error).__name__}: {error}")
        raise
    return job