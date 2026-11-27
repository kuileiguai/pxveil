"""训练数据集管线自检：规划、近音词、增强、质检、打包。

纯本地，不需要任何 TTS/ASR key：

    .\\.venv\\Scripts\\python.exe -X utf8 tests\\dataset_pipeline.py

合成与识别用替身（生成一段正弦波 / 回显预期文本），所以跑的是真正的
ffmpeg 增强、时长与音量闸门、manifest 生成和 zip 打包。

覆盖这几处曾经踩过的坑：

1. rubberband 的 pitch 是倍率不是半音，传负数会直接失败。
2. ffprobe 把时长写 stdout、volumedetect 写 stderr，共用一个「成功才返回
   输出」的 helper 会拿到空字符串，导致每条都判「无法读取时长」。
3. 近音词必须由常用字构成，否则生成的负样本没法朗读。
"""

from __future__ import annotations

import io
import json
import pathlib
import shutil
import sys
import tempfile
import wave
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import dataset  # noqa: E402


def make_tone(path: pathlib.Path, seconds: float = 1.0, rate: int = 24000) -> pathlib.Path:
    """A speech-ish stand-in: a tone with an envelope, so it has real RMS."""
    import math
    import struct

    frames = int(rate * seconds)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        payload = bytearray()
        for index in range(frames):
            envelope = math.sin(math.pi * index / frames)
            value = int(12000 * envelope * math.sin(2 * math.pi * 220 * index / rate))
            payload += struct.pack("<h", value)
        handle.writeframes(bytes(payload))
    return path


def check_near_miss() -> None:
    words = dataset.near_miss_candidates("你好小哈", 12)
    assert words, "近音词生成不出东西"
    assert "你好小哈" not in words
    assert all(len(item) >= 3 for item in words), words
    # Every generated word must be renderable: no ASCII, no punctuation.
    for item in words:
        assert not any(ch.isascii() for ch in item), f"非中文近音词：{item}"
    # The canonical confusions must appear.
    assert any("虾" in item or "花" in item or "发" in item for item in words), words
    print(f"near miss ok ({len(words)} 条)")


def check_plan() -> None:
    config = dataset.default_config()
    config["wakeWords"] = ["你好小哈"]
    config["voices"]["perVoice"] = 3
    config["negatives"]["nearMiss"] = ["你好小虾", "妮好小哈"]
    config["negatives"]["ratio"] = 2
    voices = [
        {"providerId": "tts-edge", "providerName": "Edge", "voice": "v1", "name": "甲"},
        {"providerId": "tts-edge", "providerName": "Edge", "voice": "v2", "name": "乙"},
    ]
    plans = dataset.plan_clips(config, voices, seed=7)
    positives = [plan for plan in plans if plan.kind == "positive"]
    negatives = [plan for plan in plans if plan.kind == "negative"]
    assert len(positives) == 6, len(positives)  # 2 voices × 1 word × 3
    assert negatives, "没有负样本"
    # Variation must actually vary, or the dataset is just N copies.
    speeds = {plan.speed for plan in positives}
    assert len(speeds) > 1, f"语速没有变化：{speeds}"
    estimate = dataset.estimate(plans)
    assert estimate["clips"] == len(plans)
    assert estimate["characters"] > 0

    # maxClips is a hard cap.
    config["limits"]["maxClips"] = 4
    capped = dataset.plan_clips(config, voices, seed=7)
    assert len(capped) == 4, len(capped)
    print(f"plan ok ({len(plans)} → cap {len(capped)})")


def check_pitch_ratio() -> None:
    """rubberband wants 2^(n/12); passing -3 straight through is a hard error."""
    config = dataset.default_config()
    plan = dataset.ClipPlan(
        index=0, text="你好小哈", kind="positive", provider_id="p",
        provider_name="p", voice="v", voice_name="v", speed=1.0, pitch=-3.0, volume=0.0,
    )
    filters = dataset._enhance_filters(config, plan, dataset.random.Random(0))
    joined = ",".join(filters)
    assert "rubberband" in joined, joined
    pitch_arg = float(joined.split("pitch=")[1].split(":")[0].split(",")[0])
    assert 0.5 < pitch_arg < 1.0, f"pitch 应换算成倍率：{pitch_arg}"
    assert abs(pitch_arg - 2 ** (-3 / 12)) < 0.01, pitch_arg
    print(f"pitch ratio ok ({pitch_arg:.3f})")


def check_full_job() -> None:
    config = dataset.default_config()
    config["wakeWords"] = ["你好小哈"]
    config["voices"]["perVoice"] = 2
    config["negatives"]["nearMiss"] = ["你好小虾"]
    config["negatives"]["ratio"] = 2
    config["quality"] = {"asrCheck": True, "minSeconds": 0.3, "maxSeconds": 3.0, "minRmsDb": -60}
    config["limits"]["maxClips"] = 6

    voices = [{"providerId": "p", "providerName": "P", "voice": "v", "name": "V"}]
    plans = dataset.plan_clips(config, voices, seed=3)
    assert plans

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = pathlib.Path(tmp)
        raw_dir = tmp_dir / "raw"
        raw_dir.mkdir()
        counter = {"n": 0}
        expected: dict[str, str] = {}

        class FakeClip:
            def __init__(self, path: pathlib.Path) -> None:
                self.path = path

        def fake_synthesize(plan: dataset.ClipPlan):
            counter["n"] += 1
            path = make_tone(raw_dir / f"raw{counter['n']}.wav", seconds=0.9)
            # The pipeline renames the file to `{plan.stem}.wav`, so key by stem.
            expected[plan.stem] = plan.text
            return FakeClip(path)

        def fake_transcribe(path: pathlib.Path) -> str:
            # Agree with whatever this clip was asked to say, so the ASR gate
            # passes and the rest of the pipeline is what gets exercised.
            return expected.get(path.stem, "")

        root = tmp_dir / "ds-test"
        job = dataset.JobState(id="ds-test", config=config, plans=plans, root=root)
        dataset.run_job(
            job,
            synthesize=fake_synthesize,
            transcribe=fake_transcribe,
            should_stop=lambda: False,
        )

        assert job.stage == "done", job.stage
        assert job.ok > 0, job.failures
        assert job.archive, "没有产出压缩包"

        archive = root.with_suffix(".zip")
        assert archive.is_file()
        with zipfile.ZipFile(archive) as zipped:
            names = zipped.namelist()
            assert any(name.endswith("manifest.jsonl") for name in names), names
            assert any(name.endswith("summary.json") for name in names), names
            wavs = [name for name in names if name.endswith(".wav")]
            assert wavs, names
            # The output format must be what a training pipeline expects.
            payload = zipped.read(wavs[0])
            with wave.open(io.BytesIO(payload)) as handle:
                assert handle.getframerate() == 16000, handle.getframerate()
                assert handle.getnchannels() == 1
                assert handle.getsampwidth() == 2
            summary = json.loads(zipped.read(
                next(name for name in names if name.endswith("summary.json"))
            ))
            assert summary["clips"] == job.ok

        print(f"full job ok ({job.ok} 条 / {len(wavs)} wav)")


def check_quality_gates() -> None:
    config = dataset.default_config()
    config["quality"] = {"asrCheck": True, "minSeconds": 0.5, "maxSeconds": 2.0, "minRmsDb": -60}
    plan = dataset.ClipPlan(
        index=0, text="你好小哈", kind="positive", provider_id="p",
        provider_name="p", voice="v", voice_name="v",
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = make_tone(pathlib.Path(tmp) / "a.wav", seconds=0.9)
        ok, reason = dataset.quality_ok(path, plan, config, transcript="你好小哈")
        assert ok, reason

        # A mispronunciation must be rejected.
        ok, reason = dataset.quality_ok(path, plan, config, transcript="你好小虾")
        assert not ok and "ASR" in reason, reason

        # Punctuation differences are not a mismatch.
        ok, reason = dataset.quality_ok(path, plan, config, transcript="你好，小哈。")
        assert ok, reason

        # A clip outside the duration window is rejected.
        long_path = make_tone(pathlib.Path(tmp) / "b.wav", seconds=3.0)
        ok, reason = dataset.quality_ok(long_path, plan, config, transcript="你好小哈")
        assert not ok and "时长" in reason, reason

        # Silence fails the loudness gate.
        quiet = pathlib.Path(tmp) / "silent.wav"
        with wave.open(str(quiet), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 16000)
        ok, reason = dataset.quality_ok(quiet, plan, config, transcript="你好小哈")
        assert not ok, reason
    print("quality gates ok")


def check_cancel() -> None:
    config = dataset.default_config()
    config["wakeWords"] = ["你好小哈"]
    config["voices"]["perVoice"] = 20
    config["negatives"]["nearMiss"] = []
    config["negatives"]["enabled"] = False
    plans = dataset.plan_clips(config, [{"providerId": "p", "providerName": "P",
                                         "voice": "v", "name": "V"}], seed=1)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = pathlib.Path(tmp)
        raw = make_tone(tmp_dir / "raw.wav", seconds=0.5)

        class FakeClip:
            path = raw

        job = dataset.JobState(id="ds-cancel", config=config, plans=plans,
                               root=tmp_dir / "cancel")
        # Stop after the third clip.
        state = {"n": 0}

        def stop() -> bool:
            state["n"] += 1
            return state["n"] > 3

        dataset.run_job(
            job,
            synthesize=lambda plan: FakeClip(),
            transcribe=None,
            should_stop=stop,
        )
        assert job.stage == "cancelled", job.stage
        assert job.done < job.total, (job.done, job.total)
    print("cancel ok")


def main() -> None:
    if not dataset.have_ffmpeg():
        raise SystemExit("需要 ffmpeg 才能跑这个自检")
    check_near_miss()
    check_plan()
    check_pitch_ratio()
    check_quality_gates()
    check_full_job()
    check_cancel()
    print("ALL DATASET CHECKS PASSED")


if __name__ == "__main__":
    main()
