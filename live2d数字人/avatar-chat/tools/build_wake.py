"""Build the browser-side wake assets in one step.

This is a build, not a service: it reads the local model, writes ~17MB of static
files into assets/wake/, and exits. Nothing stays running and no port is opened.

Two stages, because they need different toolchains:

  1. bundle the detector Worker   (Node + esbuild, via renderer/)
  2. pack the model + copy WASM   (Python, tools/pack_wake_wasm.py)

Only needed on a fresh checkout, another machine, or after the model changes.
Without these files the app still works — it falls back to server-side wake and
simply uploads audio while idle.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RENDERER = ROOT / "renderer"
PACKAGE = RENDERER / "node_modules" / "@sherpaw" / "kws"
OUT = ROOT / "assets" / "wake"


def which(name: str) -> str | None:
    return shutil.which(name)


def run(cmd: list[str], cwd: Path) -> None:
    print(f"  $ {' '.join(cmd)}  (in {cwd.name}/)", flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def main() -> int:
    if OUT.joinpath("kws-worker.js").is_file() and OUT.joinpath("preload.data").is_file():
        print(f"已构建：{OUT}")
        if "--force" not in sys.argv:
            print("要重建加 --force")
            return 0
    node = which("node")
    npm = which("npm") or which("npm.cmd")
    if not node or not npm:
        print("缺 Node.js/npm。装一个（https://nodejs.org）再跑，或者跳过构建——")
        print("不构建页面会自动退回服务端唤醒，功能不受影响。")
        return 1
    if not PACKAGE.is_dir():
        run([npm, "install"], RENDERER)
    run([npm, "run", "build:wake"], RENDERER)
    run([sys.executable, str(ROOT / "tools" / "pack_wake_wasm.py")], ROOT)
    print(f"\n完成 → {OUT}")
    print("这是静态文件，不用启动任何服务；重启 uvicorn 后在舞台页看到「唤醒在本地」即可。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())