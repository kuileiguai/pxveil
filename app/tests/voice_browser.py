"""Browser test: the stage page's three input paths, with a fake microphone.

Chromium is launched with `--use-fake-device-for-media-stream` and
`--use-file-for-fake-audio-capture`, so getUserMedia returns real speech from a
WAV file instead of a test tone. That exercises the actual AudioWorklet, the
actual socket framing and the actual UI state — not a mock of them.

Run:  .venv/Scripts/python.exe -X utf8 tests/voice_browser.py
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

from fixtures import ensure  # noqa: E402

BASE = "http://127.0.0.1:8011"
FIXTURES = ensure()
SHOTS = ROOT / "var" / "tmp" / "shots"

FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}{('  ' + detail) if detail else ''}", flush=True)
    if not ok:
        FAILURES.append(label)


async def run() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    # Chromium loops this file as the microphone input. `%noloop` would play it
    # once and then go silent, which is what a real user does.
    wake_wav = FIXTURES / "wake.wav"

    async with httpx.AsyncClient(base_url=BASE, timeout=30) as api:
        overview = (await api.get("/admin/api/overview")).json()
        stage = next(s for s in overview["stages"] if s["id"] == "default")
        original = json.loads(json.dumps(stage.get("voice") or {}))
        asr = stage.get("asrProviderId") or next(
            (p["id"] for p in overview["providers"] if p["kind"] == "asr"), None
        )
        await api.patch("/admin/api/stages/default", json={
            "asrProviderId": asr,
            "replySource": "rules",
            "voice": {
                "enabled": True, "language": "zh", "bargeIn": True,
                "wake": {"enabled": True, "keywords": ["你好小哈"], "threshold": 0.25,
                         "conversationSeconds": 60},
                "vad": {"minSilenceMs": 500, "minSpeechMs": 150, "maxSpeechMs": 15000},
            },
        })

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                args=[
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    f"--use-file-for-fake-audio-capture={wake_wav}",
                    "--autoplay-policy=no-user-gesture-required",
                ],
            )
            context = await browser.new_context(permissions=["microphone"])
            page = await context.new_page()
            errors: list[str] = []
            voice_frames: list[dict] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))

            def watch(ws) -> None:
                if "/ws/voice" not in ws.url:
                    return
                def on_frame(payload) -> None:
                    if isinstance(payload, bytes):
                        return
                    try:
                        voice_frames.append(json.loads(payload))
                    except json.JSONDecodeError:
                        pass
                ws.on("framereceived", on_frame)

            page.on("websocket", watch)

            await page.goto(BASE, wait_until="networkidle")
            await page.wait_for_timeout(2500)

            mic_visible = await page.locator("#mic-btn").is_visible()
            wake_visible = await page.locator("#wake-btn").is_visible()
            check("mic button shown", mic_visible)
            check("wake button shown", wake_visible)
            await page.screenshot(path=str(SHOTS / "stage-idle.png"))

            # ---- 常听 / 唤醒 ----
            if wake_visible:
                await page.click("#wake-btn")
                await page.wait_for_timeout(4000)
                state = await page.get_attribute("#wake-btn", "data-state")
                check("wake toggle turns on", state == "on", str(state))
                label = await page.inner_text(".wake-label")
                check("wake button reads 常听中", "常听" in label, label)
                await page.screenshot(path=str(SHOTS / "stage-wake-on.png"))

                # The fake mic loops 你好小哈, so the server should spot it.
                # Watch the protocol, not the status line: the next state
                # overwrites the text within a frame or two.
                for _ in range(50):
                    if any(f.get("wake") for f in voice_frames):
                        break
                    await page.wait_for_timeout(500)
                wakes = [f.get("wake") for f in voice_frames if f.get("wake")]
                check("wake word spotted in browser", bool(wakes), str(wakes))
                check("browser reached listening", any(f.get("state") == "listening" for f in voice_frames),
                      str([f.get("state") for f in voice_frames][:12]))
                await page.screenshot(path=str(SHOTS / "stage-wake-hit.png"))

                await page.click("#wake-btn")
                await page.wait_for_timeout(800)
                state = await page.get_attribute("#wake-btn", "data-state")
                check("wake toggle turns off", state == "off", str(state))

            # ---- 按住说话 ----
            box = await page.locator("#mic-btn").bounding_box()
            if box:
                await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                await page.mouse.down()
                await page.wait_for_timeout(1800)
                recording = await page.get_attribute("#mic-btn", "data-state")
                check("press shows recording", recording == "recording", str(recording))
                await page.screenshot(path=str(SHOTS / "stage-ptt.png"))
                await page.mouse.up()
                before = len(voice_frames)
                try:
                    await page.wait_for_function(
                        "() => document.querySelectorAll('.msg.user').length > 0",
                        timeout=25000,
                    )
                    transcribed = True
                except Exception:
                    transcribed = False
                check("push-to-talk produced a user bubble", transcribed,
                      json.dumps(voice_frames[before:], ensure_ascii=False)[:400])

            # ---- 文字输入 ----
            await page.fill("#input", "你是谁？")
            await page.press("#input", "Enter")
            try:
                await page.wait_for_function(
                    "() => document.querySelectorAll('.msg.bot').length > 0", timeout=20000
                )
                answered = True
            except Exception:
                answered = False
            check("typed question got a reply", answered)
            await page.screenshot(path=str(SHOTS / "stage-typed.png"))

            real_errors = [e for e in errors if "favicon" not in e.lower()]
            check("no console errors", not real_errors, str(real_errors[:3]))
            await browser.close()
    finally:
        async with httpx.AsyncClient(base_url=BASE, timeout=30) as api:
            await api.patch("/admin/api/stages/default", json={"voice": original})

    print(flush=True)
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {FAILURES}")
        return 1
    print("all browser checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))