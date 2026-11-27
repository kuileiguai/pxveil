"""诊断「喊唤醒词没反应」：逐环检查，直接指出断在哪。

    .venv/Scripts/python.exe -X utf8 tools/check_voice.py

检查顺序就是链路的顺序，第一个 ✗ 就是问题所在：

  1. 依赖（sherpa-onnx / pypinyin / numpy）
  2. 模型文件（silero VAD、KWS 权重、词表）
  3. 唤醒词能否转成模型词表里的拼音
  4. 服务端配置（舞台开了常听、绑了 ASR、模型就绪）
  5. 正在跑的服务是否已经是新代码（voiceRuntime 字段）
  6. 服务端识别能力（用真实语音跑一遍 KWS）
  7. 浏览器侧（HTTPS/localhost、麦克风权限、控制台报错）
"""

from __future__ import annotations

import json
import pathlib
import sys
import wave

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK, BAD, WARN = "✓", "✗", "!"


def line(mark: str, text: str) -> None:
    print(f"  {mark} {text}", flush=True)


def section(title: str) -> None:
    print(f"\n{title}", flush=True)


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    problems = 0

    section("1. 依赖")
    for name in ("sherpa_onnx", "pypinyin", "numpy"):
        try:
            module = __import__(name)
            line(OK, f"{name} {getattr(module, '__version__', '')}")
        except ImportError:
            line(BAD, f"{name} 没装 —— pip install sherpa-onnx pypinyin numpy")
            problems += 1

    section("2. 模型文件")
    from server import vad, wake

    vad_path = vad.model_path()
    if vad_path.is_file():
        line(OK, f"silero VAD  {vad_path.stat().st_size / 1e6:.1f}MB  {vad_path.name}")
    else:
        line(BAD, f"缺 silero VAD：{vad_path} —— 跑 tools/fetch_voice_models.py")
        problems += 1

    kws = wake.model_dir()
    weights = sorted(kws.glob("*.int8.onnx")) if kws.is_dir() else []
    if weights and (kws / "tokens.txt").is_file():
        line(OK, f"KWS 模型   {kws.name}（{len(weights)} 个 int8 权重）")
    else:
        line(BAD, f"缺 KWS 模型：{kws} —— 跑 tools/fetch_voice_models.py")
        problems += 1

    section("3. 唤醒词")
    keywords = ["你好小哈"]
    try:
        import httpx

        overview = httpx.get(f"{base}/admin/api/overview", timeout=5).json()
        stage = next((s for s in overview.get("stages", []) if s["id"] == "default"), {})
        voice = stage.get("voice") or {}
        wake_cfg = voice.get("wake") or {}
        if wake_cfg.get("keywords"):
            keywords = list(wake_cfg["keywords"])
    except Exception:
        overview = {}
        voice = {}
        wake_cfg = {}
        line(WARN, f"连不上 {base}，用默认唤醒词检查")

    spotter = wake.Spotter(keywords=keywords, threshold=float(wake_cfg.get("threshold") or 0.25))
    if spotter.ready:
        line(OK, f"唤醒词 {keywords} 都能转成模型词表里的拼音")
        line(OK, f"生成的 keywords 文件：{wake.models_root() / 'keywords.generated.txt'}")
    else:
        line(BAD, f"唤醒词无效：{spotter.error}")
        line(WARN, "换一个词，或确认每个字都在模型词表里（中文常用字基本都有）")
        problems += 1

    section("4. 服务端配置")
    if overview:
        if voice.get("enabled"):
            line(OK, "舞台已开「语音对话」")
        else:
            line(BAD, "舞台没开「语音对话」—— 管理台 → 舞台 → 语音输入 → 勾上")
            problems += 1
        if stage.get("asrProviderId"):
            line(OK, f"绑定了 ASR 供应商：{stage['asrProviderId']}")
        else:
            line(BAD, "没绑 ASR 供应商 —— 管理台 → 舞台 → 识别供应商")
            problems += 1
        if wake_cfg.get("enabled"):
            line(OK, "舞台已开「语音唤醒」")
        else:
            line(BAD, "舞台没开「语音唤醒」—— 管理台 → 舞台 → 语音唤醒")
            problems += 1
        runtime = overview.get("voiceRuntime")
        if runtime:
            line(OK, f"服务端模型就绪：wake={runtime.get('wakeReady')} vad={runtime.get('vadReady')}")
        else:
            line(BAD, "服务端跑的是旧代码（没有 voiceRuntime 字段）—— 重启服务")
            problems += 1
    else:
        line(BAD, f"连不上 {base} —— 服务没起？")
        problems += 1

    section("5. 服务端识别能力（真实语音）")
    fixture = ROOT / "var" / "tmp" / "voice-fixtures" / "wake.wav"
    if not fixture.is_file():
        line(WARN, f"没有测试语音 {fixture}；跑 tests/voice_e2e.py 会生成")
    elif spotter.ready:
        with wave.open(str(fixture), "rb") as handle:
            data = handle.readframes(handle.getnframes())
        spotter.reset()
        hits = []
        for offset in range(0, len(data), 3200):
            found = spotter.accept(data[offset : offset + 3200])
            if found:
                hits.append(found)
        if hits:
            line(OK, f"喂一段真实语音，服务端识别出：{hits}")
        else:
            line(BAD, "喂真实语音没识别出来 —— 唤醒词和录音内容对不上？")
            problems += 1

    section("6. 浏览器侧（需要你自己确认）")
    print("  · 页面地址必须是 http://127.0.0.1 / http://localhost 或 HTTPS；")
    print("    局域网 IP（192.168.x.x）浏览器会禁用麦克风。")
    print("  · 点「语音唤醒」后，输入框下方应显示「待机 · 喊名字唤醒」，")
    print("    对着麦克风说话时文字变亮并出现 ●，说明声音确实到了服务端。")
    print("  · 一直不亮 = 麦克风没采到声音（系统权限 / 选错设备 / 静音键）。")
    print("  · 亮但不唤醒 = 唤醒词或灵敏度问题，把「唤醒灵敏度」调低到 0.15 再试。")
    print("  · 按 F12 看 Console，应有 [voice] 开头的日志；没有就是连接没建立。")

    print()
    if problems:
        print(f"{problems} 处需要处理（见上面的 ✗）")
        return 1
    print("链路检查通过。若浏览器仍无反应，按第 6 节逐条确认。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())