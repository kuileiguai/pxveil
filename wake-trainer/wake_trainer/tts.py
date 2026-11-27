"""Text-to-speech helpers.

Only used to *add* material, never to stand in for the people who will actually
use the product. A voice cloned from a public corpus has the right acoustics but
not the right microphone, room or habit, which is why the upload always leads.

Edge TTS needs no key and covers the zh-CN voices well enough for supplements;
if it fails (offline, API change), the caller decides whether to continue.
"""

from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Iterable

from .audio import to_wav_16k

# Mandarin voices, spread across gender/age/accent. The dialect voices matter:
# they widen the acoustic spread far more than another read by the same voice.
ZH_VOICES = [
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-XiaoyiNeural",
    "zh-CN-YunxiNeural",
    "zh-CN-YunjianNeural",
    "zh-CN-YunxiaNeural",
    "zh-CN-YunyangNeural",
    "zh-CN-liaoning-XiaobeiNeural",
    "zh-CN-shaanxi-XiaoniNeural",
    "zh-TW-HsiaoChenNeural",
    "zh-TW-YunJheNeural",
    "zh-HK-HiuMaanNeural",
]

RATES = ["-20%", "-10%", "+0%", "+10%", "+20%"]


def voices(limit: int | None = None) -> list[str]:
    return ZH_VOICES[:limit] if limit else list(ZH_VOICES)


async def _synthesise(text: str, voice: str, rate: str, mp3: Path) -> None:
    import edge_tts

    last: Exception | None = None
    for _ in range(2):
        try:
            await edge_tts.Communicate(text, voice, rate=rate).save(str(mp3))
            if mp3.is_file() and mp3.stat().st_size > 0:
                return
        except Exception as error:  # noqa: BLE001 - reported to the job log
            last = error
    raise RuntimeError(f"TTS 失败（{voice}）：{last}")


async def _batch(items: list[dict], out_dir: Path, concurrency: int = 4) -> list[tuple[dict, bool, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(concurrency)
    results: list[tuple[dict, bool, str]] = []

    async def one(item: dict) -> None:
        async with semaphore:
            mp3 = out_dir / f"{item['name']}.mp3"
            wav = out_dir / f"{item['name']}.wav"
            try:
                await _synthesise(item["text"], item["voice"], item["rate"], mp3)
                ok, error = to_wav_16k(mp3, wav)
                results.append((item, ok, error))
            except Exception as failure:  # noqa: BLE001
                results.append((item, False, str(failure)))
            finally:
                mp3.unlink(missing_ok=True)

    await asyncio.gather(*(one(item) for item in items))
    return results


def synthesise(
    items: Iterable[dict],
    out_dir: Path,
    *,
    prefix: str,
    seed: int = 13,
    voices_pool: list[str] | None = None,
) -> list[dict]:
    """Synthesise `{text, voice?, rate?}` items into 16 kHz WAVs.

    Returns rows ready for the manifest stage:
    `{file, role, speaker, text, duration, source}`.
    """
    from .audio import probe_duration

    pool = voices_pool or voices()
    rng = random.Random(seed)
    prepared: list[dict] = []
    for index, item in enumerate(items):
        prepared.append(
            {
                "name": f"{prefix}_{index:05d}",
                "text": item["text"],
                "voice": item.get("voice") or pool[index % len(pool)],
                "rate": item.get("rate") or rng.choice(RATES),
                "role": item.get("role", "negatives"),
                "kind": item.get("kind"),
            }
        )
    if not prepared:
        return []
    results = asyncio.run(_batch(prepared, out_dir))
    rows: list[dict] = []
    for item, ok, error in results:
        if not ok:
            continue
        path = out_dir / f"{item['name']}.wav"
        rows.append(
            {
                "file": str(path),
                "role": item["role"],
                "speaker": item["voice"],
                "text": item["text"],
                "duration": round(probe_duration(path), 3),
                "source": "tts",
                "kind": item.get("kind"),
            }
        )
    return rows