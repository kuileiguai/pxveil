"""下载语音唤醒 / 端点检测所需的本地模型。

    .venv/Scripts/python.exe tools/fetch_voice_models.py

放到 var/models/（已在 .gitignore 里）。不装也能用：舞台会退回「按住说话 + 打字」，
管理台的语音唤醒开关会提示模型缺失。

许可（ROADMAP「许可证红线备忘」）：
  * silero-vad — MIT。
  * sherpa-onnx KWS — 代码 Apache-2.0，但模型来自上游、许可需逐个确认。
    商用发布前请取得书面许可，或用其自训管线训自己的唤醒词。
"""

from __future__ import annotations

import pathlib
import sys
import tarfile
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODELS = ROOT / "var" / "models"

VAD_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
KWS_NAME = "sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01"
KWS_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/"
    f"{KWS_NAME}.tar.bz2"
)


def fetch(url: str, target: pathlib.Path) -> None:
    print(f"下载 {url}")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = response.read(1 << 16)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {done / 1e6:.1f}/{total / 1e6:.1f} MB", end="", flush=True)
    print()
    partial.replace(target)


def main() -> int:
    MODELS.mkdir(parents=True, exist_ok=True)

    vad = MODELS / "silero_vad.onnx"
    if vad.is_file():
        print(f"已有 {vad.name}")
    else:
        fetch(VAD_URL, vad)

    kws = MODELS / KWS_NAME
    if (kws / "tokens.txt").is_file():
        print(f"已有 {KWS_NAME}")
    else:
        archive = MODELS / f"{KWS_NAME}.tar.bz2"
        fetch(KWS_URL, archive)
        print("解压…")
        with tarfile.open(archive, "r:bz2") as handle:
            handle.extractall(MODELS, filter="data")
        archive.unlink()

    # Only the int8 weights are used at runtime; the fp32 copies are 3x larger.
    removed = 0
    for path in kws.glob("*.onnx"):
        if ".int8." not in path.name:
            path.unlink()
            removed += 1
    if removed:
        print(f"清掉 {removed} 个 fp32 权重（运行时只用 int8）")

    sys.path.insert(0, str(ROOT))
    from server import vad as vad_module, wake as wake_module

    print()
    print("VAD  :", "就绪" if vad_module.available() else "缺失")
    print("唤醒 :", "就绪" if wake_module.available() else "缺失")
    return 0 if vad_module.available() and wake_module.available() else 1


if __name__ == "__main__":
    raise SystemExit(main())