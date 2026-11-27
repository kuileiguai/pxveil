"""Take the upload apart and turn it into 16 kHz mono WAV.

The zip is untrusted input, so extraction is explicit rather than
`extractall`: no absolute paths, no `..`, no symlinks, and a hard cap on both
file count and total bytes. Everything is normalised through ffmpeg afterwards,
which also means a `.m4a` from a phone, a `.flac` from a recorder and a `.wav`
from a colleague's laptop all arrive at the next stage in one shape.
"""

from __future__ import annotations

import csv
import json
import shutil
import stat
import zipfile
from pathlib import Path

from .audio import AUDIO_SUFFIXES, probe_duration, to_wav_16k
from .jobs import Job

NEGATIVE_DIRS = {"negative", "negatives", "neg", "false_wake", "false-wake"}
NOISE_DIRS = {"noise", "noises", "background", "bg", "music", "tv", "env"}
RIR_DIRS = {"rir", "rirs", "impulse", "reverb"}
MAX_FILES = 20000
MAX_BYTES = 2 * 1024 * 1024 * 1024


class IngestError(RuntimeError):
    pass


def _role_for(rel: Path) -> str:
    for part in rel.parts[:-1]:
        lowered = part.lower()
        if lowered in NEGATIVE_DIRS:
            return "negatives"
        if lowered in NOISE_DIRS:
            return "noise"
        if lowered in RIR_DIRS:
            return "rir"
    return "positives"


def _safe_members(archive: zipfile.ZipFile, job: Job) -> list[zipfile.ZipInfo]:
    members: list[zipfile.ZipInfo] = []
    total = 0
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        pure = Path(name)
        if pure.is_absolute() or ".." in pure.parts:
            raise IngestError(f"压缩包里有越界路径：{name}")
        mode = info.external_attr >> 16
        if mode and stat.S_ISLNK(mode):
            raise IngestError(f"压缩包里有符号链接：{name}")
        if info.is_dir():
            continue
        total += info.file_size
        if total > MAX_BYTES:
            raise IngestError(f"压缩包解压后超过 {MAX_BYTES // (1 << 20)}MB")
        members.append(info)
        if len(members) > MAX_FILES:
            raise IngestError(f"压缩包文件数超过 {MAX_FILES}")
    return members


def _extract(archive_path: Path, target: Path, job: Job) -> list[tuple[Path, Path]]:
    """Return [(extracted_path, relative_path)]."""
    target.mkdir(parents=True, exist_ok=True)
    out: list[tuple[Path, Path]] = []
    with zipfile.ZipFile(archive_path) as archive:
        for info in _safe_members(archive, job):
            rel = Path(info.filename.replace("\\", "/"))
            # Flatten directories: two `01.wav` in different folders must not
            # overwrite each other, and the role is recorded separately.
            flat = Path("__".join(rel.parts))
            dest = target / flat
            with archive.open(info) as source, dest.open("wb") as sink:
                shutil.copyfileobj(source, sink)
            out.append((dest, rel))
    return out


def _collect(directory: Path) -> list[tuple[Path, Path]]:
    target = Path(directory)
    return [
        (path, path.relative_to(target))
        for path in sorted(target.rglob("*"))
        if path.is_file()
    ]


def _metadata(files: list[tuple[Path, Path]]) -> dict[str, dict[str, str]]:
    """Parse any `metadata.csv` in the upload: file,speaker,text (headers optional)."""
    table: dict[str, dict[str, str]] = {}
    for path, rel in files:
        if path.suffix.lower() != ".csv":
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue
        rows = list(csv.reader(text.splitlines()))
        if not rows:
            continue
        header = [cell.strip().lower() for cell in rows[0]]
        has_header = any(cell in {"file", "path", "filename"} for cell in header)
        start = 1 if has_header else 0
        columns = header if has_header else ["file", "speaker", "text"]
        for row in rows[start:]:
            record = dict(zip(columns, (cell.strip() for cell in row)))
            name = (record.get("file") or record.get("path") or record.get("filename") or "").strip()
            if not name:
                continue
            key = Path(name.replace("\\", "/")).name
            table[key] = {
                "speaker": record.get("speaker", ""),
                "text": record.get("text", ""),
            }
    return table


def _speaker_for(name: str, meta: dict[str, dict[str, str]]) -> str:
    if meta.get("speaker"):
        return meta["speaker"]
    # `spk01_03.wav` / `lisi-2.wav` → the bit before the first separator.
    stem = Path(name).stem
    for sep in ("_", "-", "."):
        if sep in stem:
            head = stem.split(sep, 1)[0].strip()
            if head:
                return head
    return stem or "spk"


def ingest(job: Job) -> dict:
    source = job.option("audio")
    if not source:
        raise IngestError("没有指定 audio（zip 或目录）")
    source_path = Path(source).expanduser()
    if not source_path.exists():
        raise IngestError(f"找不到上传文件：{source_path}")

    raw = job.ensure("raw")
    sources = [source_path]
    extra = job.option("extra_zip")
    if extra:
        extra_path = Path(extra).expanduser()
        if extra_path.is_file():
            sources.append(extra_path)
    files: list[tuple[Path, Path]] = []
    for index, source_item in enumerate(sources):
        if source_item.is_file():
            files += _extract(source_item, raw / str(index), job)
        else:
            files += _collect(source_item)

    meta = _metadata(files)
    rows: list[dict] = []
    counters = {"positives": 0, "negatives": 0, "noise": 0, "rir": 0, "skipped": 0}
    audio_files = [(path, rel) for path, rel in files if path.suffix.lower() in AUDIO_SUFFIXES]
    if not audio_files:
        raise IngestError("压缩包里没有可识别的音频（wav/flac/mp3/m4a/ogg…）")

    for index, (path, rel) in enumerate(audio_files, 1):
        job.check_cancel()
        role = _role_for(rel)
        target = job.path(role) / f"{Path(rel).stem}.wav"
        target.parent.mkdir(parents=True, exist_ok=True)
        unique = target
        counter = 1
        while unique.exists():
            unique = target.with_name(f"{target.stem}_{counter}.wav")
            counter += 1
        ok, error = to_wav_16k(path, unique)
        if not ok:
            counters["skipped"] += 1
            job.log(f"跳过 {rel}：{error or 'ffmpeg 转换失败'}")
            continue
        duration = probe_duration(unique)
        if duration <= 0:
            counters["skipped"] += 1
            unique.unlink(missing_ok=True)
            continue
        counters[role] += 1
        record = {
            "file": str(unique.relative_to(job.root)),
            "role": role,
            "duration": round(duration, 3),
        }
        if role not in ("noise", "rir"):
            info = meta.get(Path(rel).name, {})
            record["speaker"] = _speaker_for(Path(rel).name, info)
            record["text"] = info.get("text") or (job.state["wake_word"] if role == "positives" else "")
        rows.append(record)
        if index % 50 == 0:
            job.progress("ingest", index, len(audio_files), f"{counters['positives']} 正 / {counters['negatives']} 负")

    job.path("ingest.json").write_text(
        json.dumps({"rows": rows, "counters": counters}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    job.counts(**counters)
    job.log(
        f"ingest：正样本 {counters['positives']}，负样本 {counters['negatives']}，"
        f"噪声 {counters['noise']}，混响 {counters['rir']}，跳过 {counters['skipped']}"
    )
    if counters["positives"] == 0:
        raise IngestError("没有任何正样本；请把念唤醒词的录音放在 positives/ 或压缩包根目录")
    return {"rows": rows, "counters": counters}


def load_ingest(job: Job) -> dict:
    path = job.path("ingest.json")
    if not path.is_file():
        raise IngestError("还没有 ingest 产物，先跑 ingest 阶段")
    return json.loads(path.read_text(encoding="utf-8"))