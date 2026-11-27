"""Pack the local KWS model into the browser WASM asset bundle.

Client-side wake needs the same model the server uses, in the shape the
sherpa-onnx WASM build expects: one concatenated `preload.data` blob plus a
`preload.js.metadata` byte-range table. That format is trivial — no emscripten
packer required — so we build it from the ONNX files already on disk instead of
downloading a 13MB prebuilt pack (HuggingFace is unreachable from some networks,
and the prebuilt packs ship fp32 weights we do not need).

Output goes to assets/wake/, next to the bundled worker and kws.wasm:

    assets/wake/preload.data          concatenated decoder/encoder/joiner/tokens
    assets/wake/preload.js.metadata   {"files":[{filename,start,end}...]}

Run after tools/fetch_voice_models.py. Re-run whenever the model changes.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import wake  # noqa: E402 - needs ROOT on the path

OUT = ROOT / "assets" / "wake"
# The WASM build reads these exact names from its virtual filesystem.
NAMES = ("decoder.onnx", "encoder.onnx", "joiner.onnx", "tokens.txt")


def pack() -> Path:
    base = wake.model_dir()
    if not wake.available():
        raise SystemExit(f"KWS 模型没装：先跑 tools/fetch_voice_models.py（缺 {base}）")
    picked = []
    for kind in ("decoder", "encoder", "joiner"):
        path = wake._pick(base, kind)
        if path is None:
            raise SystemExit(f"缺 {kind} 模型文件：{base}")
        picked.append(path)
    picked.append(base / "tokens.txt")

    OUT.mkdir(parents=True, exist_ok=True)
    files = []
    offset = 0
    blob = OUT / "preload.data"
    with blob.open("wb") as out:
        for name, path in zip(NAMES, picked):
            data = path.read_bytes()
            out.write(data)
            files.append({"filename": f"/{name}", "start": offset, "end": offset + len(data)})
            offset += len(data)
    meta = {"files": files, "remote_package_size": offset}
    (OUT / "preload.js.metadata").write_text(json.dumps(meta), encoding="utf-8")
    # The browser validates keyword tokens against the model vocabulary; ship
    # the same tokens.txt so client and server agree on what is spellable.
    shutil.copyfile(base / "tokens.txt", OUT / "tokens.txt")
    print(f"packed {offset / 1e6:.2f}MB -> {blob}")
    for entry, path in zip(files, picked):
        print(f"  {entry['filename']:16} {path.name}")
    return blob


def engine() -> None:
    """Copy the WASM engine out of node_modules so assets/ is self-contained.

    The bundled worker resolves `new URL("./prebuilt/kws.wasm", self.location)`,
    and the package exposes no override, so the subdirectory name is fixed.
    """
    src = ROOT / "renderer" / "node_modules" / "@sherpaw" / "kws" / "dist" / "prebuilt" / "kws.wasm"
    if not src.is_file():
        raise SystemExit("缺 kws.wasm：先在 renderer/ 里 npm install @sherpaw/kws")
    target = OUT / "prebuilt" / "kws.wasm"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, target)
    print(f"engine {target.stat().st_size / 1e6:.2f}MB -> {target}")


if __name__ == "__main__":
    pack()
    engine()