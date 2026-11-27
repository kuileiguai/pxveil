"""Job workspace and state.

Everything a job produces lives under one directory, and every stage reads from
disk rather than from the previous stage's memory. That is what makes
`--stages evaluate` usable on a month-old job, and what makes a crash at epoch
7 of training cost you only the training.

    work/<job_id>/
        job.json          state, options, completed stages
        logs.txt          append-only, timestamped
        cancel.flag       presence means "stop at the next checkpoint"
        raw/              original upload pieces
        positives/        normalised 16 kHz mono WAVs
        negatives/        user-supplied + synthesised negatives
        noise/            background / music / TV material
        augmented/        training variants
        manifests/        icefall lhotse cuts
        exp_finetune/     icefall training output
        export/           ONNX + tokens.txt
        report/           report.json, report.md, curves
"""

from __future__ import annotations

import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import STAGES

STATE_FILE = "job.json"
LOG_FILE = "logs.txt"
CANCEL_FILE = "cancel.flag"


def new_job_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Job:
    root: Path
    state: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------ persistence

    @classmethod
    def create(cls, workdir: Path, options: dict[str, Any]) -> "Job":
        job_id = options.get("job_id") or new_job_id()
        root = (workdir / job_id).resolve()
        root.mkdir(parents=True, exist_ok=True)
        job = cls(
            root=root,
            state={
                "id": job_id,
                "status": "queued",
                "created": _now(),
                "updated": _now(),
                "stage": None,
                "completed": [],
                "error": None,
                "options": options,
                "wake_word": options.get("wake_word", ""),
                "counts": {},
                "progress": None,
            },
        )
        job.save()
        job.log(f"任务 {job_id} 创建：唤醒词「{job.state['wake_word']}」")
        return job

    @classmethod
    def load(cls, root: Path) -> "Job":
        path = Path(root) / STATE_FILE
        if not path.is_file():
            raise FileNotFoundError(f"不是任务目录：{root}")
        return cls(root=Path(root).resolve(), state=json.loads(path.read_text(encoding="utf-8")))

    def save(self) -> None:
        self.state["updated"] = _now()
        target = self.root / STATE_FILE
        temp = target.with_suffix(".json.tmp")
        temp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, target)

    # ------------------------------------------------------------------ paths

    def path(self, name: str) -> Path:
        return self.root / name

    def ensure(self, *names: str) -> Path:
        for name in names:
            (self.root / name).mkdir(parents=True, exist_ok=True)
        return self.root / names[-1]

    # ------------------------------------------------------------------ flags

    @property
    def cancelled(self) -> bool:
        return (self.root / CANCEL_FILE).exists()

    def cancel(self) -> None:
        (self.root / CANCEL_FILE).write_text(_now(), encoding="utf-8")
        self.log("收到取消请求，会在下一个检查点停下")
        self.save()

    def check_cancel(self) -> None:
        """Raise inside long loops so a cancel lands within seconds, not hours."""
        if self.cancelled:
            raise Cancelled()

    # ------------------------------------------------------------- bookkeeping

    def log(self, message: str) -> None:
        line = f"[{_now()}] {message}\n"
        with (self.root / LOG_FILE).open("a", encoding="utf-8") as handle:
            handle.write(line)

    def tail(self, lines: int = 40) -> list[str]:
        path = self.root / LOG_FILE
        if not path.is_file():
            return []
        return path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]

    def progress(self, stage: str, done: int, total: int, note: str = "") -> None:
        self.state["stage"] = stage
        self.state["progress"] = {"done": done, "total": max(total, 0), "note": note, "at": _now()}
        self.save()

    def done(self, stage: str) -> bool:
        return stage in self.state.get("completed", [])

    def mark_done(self, stage: str) -> None:
        completed = self.state.setdefault("completed", [])
        if stage not in completed:
            completed.append(stage)
        self.state["progress"] = None
        self.save()
        self.log(f"阶段完成：{stage}")

    def set_status(self, status: str, error: str | None = None) -> None:
        self.state["status"] = status
        self.state["error"] = error
        self.save()

    def counts(self, **values: Any) -> None:
        self.state.setdefault("counts", {}).update(values)
        self.save()

    def option(self, key: str, default: Any = None) -> Any:
        return (self.state.get("options") or {}).get(key, default)

    # ----------------------------------------------------------------- summary

    def summary(self) -> dict[str, Any]:
        state = dict(self.state)
        state["root"] = str(self.root)
        state["log"] = self.tail(20)
        state["next_stage"] = next((s for s in STAGES if s not in state.get("completed", [])), None)
        return state


class Cancelled(RuntimeError):
    """The operator asked the job to stop; not a failure."""