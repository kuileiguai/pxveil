"""Admin console smoke test: every view renders without a console error.

Splitting admin.js into modules can only break in the browser, so this drives
the real page: click each rail entry, wait for the view to settle, and fail on
any uncaught exception or console error. It also counts the rendered rows per
view, which catches a module that loaded but rendered nothing.

Run:  .venv/Scripts/python.exe -X utf8 tests/admin_browser.py [port]
"""

from __future__ import annotations

import asyncio
import sys

from playwright.async_api import async_playwright

PORT = sys.argv[1] if len(sys.argv) > 1 else "8000"
BASE = f"http://127.0.0.1:{PORT}"

VIEWS = [
    "stages", "models", "life", "asr", "tts", "llm", "knowledge", "rules",
    "glossary", "speakers", "motionlab", "params", "dataset", "console",
]


async def main() -> int:
    errors: list[str] = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        await page.goto(f"{BASE}/admin/", wait_until="networkidle")
        await page.wait_for_selector("#view-stages:not(.hidden)", timeout=15000)

        # The rail starts folded (first visit). Unfold everything so every
        # entry is clickable, then restore nothing — this is a throwaway page.
        await page.evaluate(
            """() => {
                localStorage.setItem('avatar-admin.nav-groups', JSON.stringify([]))
                for (const g of document.querySelectorAll('.nav-group')) g.classList.remove('collapsed')
            }"""
        )

        for view in VIEWS:
            await page.click(f'.nav-item[data-view="{view}"]')
            await page.wait_for_selector(f"#view-{view}:not(.hidden)", timeout=10000)
            await page.wait_for_timeout(400)
            title = await page.text_content("#view-title")
            rows = await page.eval_on_selector_all(f"#view-{view} .card, #view-{view} .stat, #view-{view} .row",
                                                   "els => els.length")
            print(f"  {view:<11} title={title!r:<12} nodes={rows}")

        await browser.close()

    if errors:
        print("\nFAILURES:")
        for e in errors:
            print("  ", e)
        return 1
    print("\nALL ADMIN VIEWS RENDERED CLEAN")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
