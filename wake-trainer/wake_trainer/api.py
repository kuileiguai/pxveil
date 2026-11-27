"""HTTP surface: upload → job → status → artifacts.

The CLI and the API drive the same pipeline. The API only adds an upload
endpoint and a background thread per job; nothing about the stages changes.

Set WAKE_TRAINER_TOKEN to require `Authorization: Bearer <token>` on every
endpoint except /health.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
import zipfile
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from . import STAGES, __version__
from .jobs import Job
from .pipeline import parse_stages, run as run_pipeline

MAX_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024


def _auth():
    token = os.environ.get("WAKE_TRAINER_TOKEN", "").strip()
    if not token:
        return lambda: None

    from fastapi import Header

    def check(authorization: str | None = Header(default=None)) -> None:
        if authorization != f"Bearer {token}":
            raise HTTPException(status_code=401, detail="unauthorized")

    return check


def _zip(job: Job, target: Path) -> Path:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder in ("package", "report", "export"):
            root = job.path(folder)
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(job.root))
    return target


def _run(job: Job, stages: list[str] | None, force: bool) -> None:
    try:
        run_pipeline(job, stages, force=force)
    except Exception:  # noqa: BLE001 - already written to the job
        pass


def create_app(workdir: Path) -> FastAPI:
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    uploads = workdir / "_uploads"
    uploads.mkdir(exist_ok=True)
    app = FastAPI(title="wake-trainer", version=__version__)
    guard = _auth()

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "version": __version__, "stages": list(STAGES)}

    @app.get("/v1/jobs", dependencies=[Depends(guard)])
    def list_jobs(limit: int = 50) -> list[dict]:
        rows = []
        for path in sorted(workdir.iterdir(), reverse=True):
            if not (path / "job.json").is_file():
                continue
            try:
                rows.append(Job.load(path).summary())
            except Exception:  # noqa: BLE001
                continue
            if len(rows) >= limit:
                break
        return rows

    @app.post("/v1/jobs", dependencies=[Depends(guard)])
    async def create_job(
        wake_word: str = Form(...),
        audio: UploadFile = File(...),
        negatives: UploadFile | None = File(None),
        options: str = Form("{}"),
    ) -> JSONResponse:
        if not wake_word.strip():
            raise HTTPException(status_code=400, detail="wake_word 不能为空")
        try:
            extra = json.loads(options or "{}")
        except json.JSONDecodeError as error:
            raise HTTPException(status_code=400, detail=f"options 不是合法 JSON：{error}") from error

        token = uuid.uuid4().hex
        saved = await _save(audio, uploads / f"{token}-audio.zip")
        payload = {
            "wake_word": wake_word.strip(),
            "audio": str(saved),
            **{key: value for key, value in extra.items() if value is not None},
            "job_id": extra.get("job_id") or token[:12],
        }
        if negatives is not None:
            extra_negative = await _save(negatives, uploads / f"{token}-negatives.zip")
            payload["negatives_zip"] = str(extra_negative)

        job = Job.create(workdir, payload)
        if negatives is not None:
            # Merge the second upload into the same directory the ingest stage
            # reads, so a caller can split positives and negatives across two
            # files instead of building one zip.
            target = job.ensure("extra") / "negatives.zip"
            shutil.copy2(payload["negatives_zip"], target)
            payload["extra_zip"] = str(target)
            job.save()

        stages = parse_stages(extra.get("stages")) if extra.get("stages") else None
        thread = threading.Thread(
            target=_run, args=(job, stages, bool(extra.get("force"))), daemon=True
        )
        thread.start()
        return JSONResponse({"id": job.state["id"], "status": job.state["status"]}, status_code=202)

    @app.get("/v1/jobs/{job_id}", dependencies=[Depends(guard)])
    def get_job(job_id: str) -> dict:
        return _load(job_id).summary()

    @app.get("/v1/jobs/{job_id}/report", dependencies=[Depends(guard)])
    def get_report(job_id: str):
        job = _load(job_id)
        path = job.path("report/report.md")
        if path.is_file():
            return FileResponse(path, media_type="text/markdown; charset=utf-8")
        data = job.path("report/report.json")
        if data.is_file():
            return FileResponse(data, media_type="application/json")
        raise HTTPException(status_code=404, detail="还没有报告")

    @app.get("/v1/jobs/{job_id}/artifacts", dependencies=[Depends(guard)])
    def get_artifacts(job_id: str):
        job = _load(job_id)
        if not (job.path("package").is_dir() or job.path("report").is_dir()):
            raise HTTPException(status_code=404, detail="还没有产物")
        target = job.path("artifacts.zip")
        _zip(job, target)
        return FileResponse(target, media_type="application/zip", filename=f"{job_id}.zip")

    @app.post("/v1/jobs/{job_id}/cancel", dependencies=[Depends(guard)])
    def cancel(job_id: str) -> dict:
        job = _load(job_id)
        job.cancel()
        return {"id": job.state["id"], "status": job.state["status"]}

    def _load(job_id: str) -> Job:
        path = workdir / job_id
        if not (path / "job.json").is_file():
            raise HTTPException(status_code=404, detail="任务不存在")
        return Job.load(path)

    return app


async def _save(upload: UploadFile, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with target.open("wb") as sink:
        while True:
            block = await upload.read(1 << 20)
            if not block:
                break
            written += len(block)
            if written > MAX_UPLOAD_BYTES:
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="上传超过 4GB")
            sink.write(block)
    return target