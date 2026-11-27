"""Speech fixtures for the voice tests.

Real speech, not a tone: Edge TTS synthesises the lines and ffmpeg converts them
to 16 kHz mono WAV. Generated on demand into var/tmp/voice-fixtures (gitignored),
so a fresh clone can run the tests without checking in binaries.

Requires network for the first run, plus ffmpeg on PATH.
"""

from __future__ import annotations

import asyncio
import pathlib
import shutil
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIR = ROOT / "var" / "tmp" / "voice-fixtures"

LINES = {
    "wake": "你好小哈",
    "q1": "你是谁呀？",
    "q2": "现在几点了？",
    "barge": "等一下，我换个问题。",
}
VOICE = "zh-CN-XiaoxiaoNeural"


async def _synth(name: str, text: str) -> None:
    import edge_tts

    mp3 = DIR / f"{name}.mp3"
    await edge_tts.Communicate(text, VOICE).save(str(mp3))
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3),
         "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(DIR / f"{name}.wav")],
        check=True,
    )
    mp3.unlink()


def silence(seconds: int = 30) -> pathlib.Path:
    """A silent WAV, for proving the idle path uploads nothing.

    No TTS or ffmpeg needed — the whole point is the absence of speech.
    """
    import wave

    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / "silence.wav"
    if not path.is_file():
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 16000 * seconds)
    return path


def ensure() -> pathlib.Path:
    """Generate any missing fixture. Returns the fixture directory."""
    missing = [name for name in LINES if not (DIR / f"{name}.wav").is_file()]
    if not missing:
        return DIR
    if shutil.which("ffmpeg") is None:
        raise SystemExit("需要 ffmpeg 才能生成语音测试样本：装一个并加进 PATH")
    DIR.mkdir(parents=True, exist_ok=True)
    print(f"生成语音样本：{', '.join(missing)}")
    asyncio.run(_all(missing))
    return DIR


async def _all(names: list[str]) -> None:
    for name in names:
        await _synth(name, LINES[name])


__all__ = ["ensure", "silence", "DIR", "LINES"]