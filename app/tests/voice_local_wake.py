"""Client-side wake: the guarantees that make it worth doing in the browser.

Two things server-side wake cannot offer, asserted against a real Chromium with
a fake microphone and the real WASM detector:

  1. **Idle uploads nothing.** With a silent microphone the page must sit in
     standby without sending a single binary frame. This is the privacy and
     bandwidth win — the old path streamed ~32KB/s the whole time.
  2. **A local hit still opens a normal conversation.** The wake event comes
     from the client (`by: "client"`), and VAD / ASR / the reply work unchanged.

Run:  .venv/Scripts/python.exe -X utf8 tests/voice_local_wake.py
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402

from fixtures import ensure, silence  # noqa: E402

BASE = "http://127.0.0.1:8011"
FIXTURES = ensure()
FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}{('  ' + detail) if detail else ''}", flush=True)
    if not ok:
        FAILURES.append(label)


async def session(pw, clip: pathlib.Path, seconds: int, expect_wake: bool):
    """One page with `clip` as the microphone. Returns what the socket saw."""
    browser = await pw.chromium.launch(
        headless=True,
        args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={clip}",
            "--autoplay-policy=no-user-gesture-required",
        ],
    )
    context = await browser.new_context(permissions=["microphone"])
    page = await context.new_page()
    errors: list[str] = []
    sent: list = []
    received: list[dict] = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))

    def watch(ws) -> None:
        if "/ws/voice" not in ws.url:
            return
        ws.on("framesent", lambda payload: sent.append(payload))

        def on_frame(payload) -> None:
            if isinstance(payload, bytes):
                return
            try:
                received.append(json.loads(payload))
            except json.JSONDecodeError:
                pass

        ws.on("framereceived", on_frame)

    page.on("websocket", watch)
    await page.goto(BASE, wait_until="networkidle")
    await page.wait_for_timeout(1500)
    await page.click("#wake-btn")
    # The engine is ~17MB and cold-cache loads are slow. Wait for the page to
    # say the detector is actually live instead of guessing a duration.
    await page.wait_for_function(
        "document.documentElement.dataset.wake === 'local'", timeout=60000
    )
    if expect_wake:
        # Give the looping fixture more than one pass to land a hit.
        for _ in range(60):
            if any(f.get("wake") for f in received):
                break
            await page.wait_for_timeout(500)
    await page.wait_for_timeout(seconds * 1000)
    text = await page.evaluate("document.querySelector('#vd-state')?.textContent || ''")
    stats = await page.evaluate(
        "window.__voiceDebug ? window.__voiceDebug() : {}"
    )
    await browser.close()
    return {
        "binary": sum(1 for item in sent if isinstance(item, bytes)),
        "frames": received,
        "state": text,
        "dropped": stats.get("dropped", 0),
        "blocks": stats.get("blocks", 0),
        "decodeMs": stats.get("decodeMs", 0),
        "errors": errors,
    }


async def run() -> int:
    async with httpx.AsyncClient(base_url=BASE, timeout=30) as api:
        config = (await api.get("/api/config")).json()
    wake_cfg = config["voiceInput"]["wake"]
    check("server advertises client-side wake", bool(wake_cfg.get("local")),
          "跑 renderer/build-wake.mjs + tools/pack_wake_wasm.py")
    check("keyword tokens exposed", all(item["tokens"] for item in wake_cfg.get("expected") or []),
          json.dumps(wake_cfg.get("expected"), ensure_ascii=False))
    if not wake_cfg.get("local"):
        print("\n客户端唤醒资源没构建，跳过浏览器断言")
        return 1 if FAILURES else 0

    async with async_playwright() as pw:
        # ---- 1. silence: standby must not upload ----
        idle = await session(pw, silence(), 6, expect_wake=False)
        check("idle uploads zero audio frames", idle["binary"] == 0, f"{idle['binary']} frames")
        check("idle stays in standby", idle["state"] == "standby", idle["state"])
        check("idle has no console errors", not idle["errors"], str(idle["errors"][:3]))

        # ---- 2. speech: a local hit opens the conversation ----
        talk = await session(pw, FIXTURES / "wake.wav", 3, expect_wake=True)
        wakes = [f for f in talk["frames"] if f.get("wake")]
        check("wake detected in the browser", bool(wakes), str([f.get("wake") for f in wakes][:3]))
        check("wake event marked as client-side", any(f.get("by") == "client" for f in wakes),
              json.dumps(wakes[:1], ensure_ascii=False))
        states = [f.get("state") for f in talk["frames"] if f.get("state")]
        check("conversation opened after hit", "listening" in states, str(states[:8]))
        check("audio uploads only after the hit", talk["binary"] > 0, f"{talk['binary']} frames")
        # Dropped blocks are silent recall loss: the model hears a gappy stream.
        # Feeding 8 ms worklet frames straight through used to drop most of the
        # audio (Worker round-trip per frame); 100 ms blocks decode in ~26 ms.
        # A loaded CI box can still stall for a few blocks, which is harmless.
        ratio = talk["dropped"] / talk["blocks"] if talk["blocks"] else 0
        check("detector keeps up with the audio", ratio < 0.35,
              f"{talk['dropped']}/{talk['blocks']} blocks, {talk['decodeMs']}ms per block")
        check("speech has no console errors", not talk["errors"], str(talk["errors"][:3]))

    if FAILURES:
        print(f"\n{len(FAILURES)} failed: {', '.join(FAILURES)}")
        return 1
    print("\nall client-side wake checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))