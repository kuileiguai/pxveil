"""Audio helpers: the shared metal, plus a few gates this service needs.

The heavy lifting (near-miss generation, Opus round-trip, ffprobe parsing) is
vendored verbatim from avatar-chat's dataset pipeline in `_corpus.py`. What is
new here is the part that pipeline did not need because its input was TTS:
normalising arbitrary uploads, and measuring whether a clip is usable at all.
"""

from __future__ import annotations

import functools
import hashlib
import re
import shutil
import subprocess
from pathlib import Path

from ._corpus import (  # noqa: F401  (re-exported on purpose)
    SAMPLE_RATE,
    _run,
    have_ffmpeg,
    near_miss_candidates,
    normalize_text,
    opus_roundtrip,
    pack_zip,
    pinyin_signature,
    probe_duration,
    rms_db,
)

AUDIO_SUFFIXES = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff"}


@functools.lru_cache(maxsize=1)
def ffmpeg_filters() -> frozenset[str]:
    """Names of the filters this ffmpeg was built with.

    `rubberband` is the one that matters: it shifts tempo without shifting
    pitch, which is what keeps a sped-up clip sounding human. Debian's ffmpeg
    usually has it, Ubuntu's default package often does not.
    """
    if not have_ffmpeg():
        return frozenset()
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=30
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return frozenset()
    names = set()
    for line in out.splitlines():
        parts = line.split()
        # " ... rubberband        A->A       Apply time-stretching ..."
        if len(parts) >= 3 and re.fullmatch(r"[A-Za-z0-9_]+", parts[1]):
            names.add(parts[1])
    return frozenset(names)


def has_filter(name: str) -> bool:
    return name in ffmpeg_filters()


def to_wav_16k(source: Path, target: Path) -> tuple[bool, str]:
    """Normalise anything ffmpeg can read into 16 kHz mono 16-bit PCM."""
    target.parent.mkdir(parents=True, exist_ok=True)
    return _run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(source),
            "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le",
            str(target),
        ]
    )


def levels_db(path: Path) -> tuple[float, float]:
    """(mean, max) volume in dB. max near 0 means the clip is clipping."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0.0, 0.0
    text = result.stderr or ""
    mean = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", text)
    peak = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", text)
    return (
        float(mean.group(1)) if mean else 0.0,
        float(peak.group(1)) if peak else 0.0,
    )


def sha1_of(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------- pinyin tokens

def word_tokens(word: str, vocabulary: set[str]) -> list[str]:
    """Chinese phrase → model tokens, identical to avatar-chat's `wake.word_tokens`.

    Every token must exist in tokens.txt or the whole word is dropped: a
    keyword file with an unknown token makes sherpa-onnx fail at load time.
    """
    try:
        from pypinyin import Style, pinyin
    except Exception:
        return []
    initials = pinyin(word, style=Style.INITIALS, strict=False)
    finals = pinyin(word, style=Style.FINALS_TONE, strict=False)
    parts: list[str] = []
    for initial, final in zip(initials, finals):
        if initial and initial[0]:
            parts.append(initial[0])
        if final and final[0]:
            parts.append(final[0])
    if not parts or any(part not in vocabulary for part in parts):
        return []
    return parts


def vocabulary(tokens_file: Path) -> set[str]:
    try:
        text = tokens_file.read_text(encoding="utf-8")
    except OSError:
        return set()
    return {line.split()[0] for line in text.splitlines() if line.strip()}


def keywords_line(word: str, tokens: list[str], score: float, threshold: float) -> str:
    """One line of a sherpa-onnx keywords file.

    `:score` is the boost, `#threshold` is the trigger. Writing `:0.25` here
    would be parsed as a second score and silently disable the wake word.
    """
    return f"{' '.join(tokens)} :{score} #{threshold} @{word}"


def which_tools(*names: str) -> dict[str, str | None]:
    return {name: shutil.which(name) for name in names}