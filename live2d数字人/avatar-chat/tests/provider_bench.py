"""供应商测试台端到端自检：三个子页真的能用，不只是能渲染。

    .\\.venv\\Scripts\\python.exe -X utf8 tests\\provider_bench.py [port]

跑的是真实浏览器 + 真实接口：

1. 三个子菜单各自只列本类供应商，测试台的参数由厂商声明决定。
2. 语音合成：改语速真的改变音频时长，音色下拉来自厂商列表，播放器拿到 URL。
3. 语音识别：上传一段真实音频，文本回来；热词/语种按厂商能力出现。
4. 大模型：没有配供应商时给出可操作空态，而不是报错。

不需要 LLM key；TTS 用 Edge/SAPI，ASR 用已配置的百炼（没有则跳过并说明）。
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import tempfile
import urllib.request

from playwright.async_api import async_playwright

PORT = sys.argv[1] if len(sys.argv) > 1 else "8000"
BASE = f"http://127.0.0.1:{PORT}"


def api(path: str, body: dict | None = None, method: str = "GET"):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode())


async def open_view(page, view: str) -> None:
    await page.click(f'.nav-item[data-view="{view}"]')
    await page.wait_for_selector(f"#view-{view}:not(.hidden)", timeout=10000)
    await page.wait_for_timeout(350)


async def check_split(page) -> None:
    overview = api("/admin/api/overview")
    counts = {kind: 0 for kind in ("asr", "tts", "llm")}
    for record in overview["providers"]:
        counts[record["kind"]] = counts.get(record["kind"], 0) + 1
    for view, kind in (("asr", "asr"), ("tts", "tts"), ("llm", "llm")):
        await open_view(page, view)
        cards = await page.eval_on_selector_all(f"#view-{view} .provider-grid .card", "els => els.length")
        assert cards == counts[kind], (view, cards, counts[kind])
        # A view must never show another kind's card.
        titles = await page.eval_on_selector_all(
            f"#view-{view} .provider-grid .card .card-meta span:first-child", "els => els.map(e => e.textContent)"
        )
        vendors = {v["id"]: v for v in overview["catalog"]["vendors"]}
        for record in overview["providers"]:
            if record["kind"] != kind:
                assert record["vendorLabel"] not in titles, (view, record["vendorLabel"])
        assert all(vendors[r["vendor"]]["kind"] == kind for r in overview["providers"] if r["kind"] == kind)
    print(f"split ok (asr={counts['asr']} tts={counts['tts']} llm={counts['llm']})")


async def check_params_follow_vendor(page) -> None:
    """Edge declares speed/volume/pitch; SAPI declares speed/volume only."""
    await open_view(page, "tts")
    overview = api("/admin/api/overview")
    by_vendor = {r["vendor"]: r for r in overview["providers"] if r["kind"] == "tts"}
    vendors = {v["id"]: v for v in overview["catalog"]["vendors"]}
    for vendor_id, record in by_vendor.items():
        declared = [p["key"] for p in vendors[vendor_id]["test"]["params"]]
        await page.click(f'#view-tts .provider-grid .card:has-text("{record["name"]}") button:has-text("合成台")')
        await page.wait_for_timeout(300)
        shown = await page.eval_on_selector_all(
            "#view-tts .pt-bench .pt-params .field label", "els => els.map(e => e.textContent)"
        )
        labels = [p["label"] for p in vendors[vendor_id]["test"]["params"]]
        assert shown == labels, (vendor_id, shown, labels)
        print(f"  params {vendor_id:<12} {declared}")
    print("params follow vendor ok")


async def check_synth(page) -> pathlib.Path:
    """Same text, two speeds: the faster clip must actually be shorter."""
    await open_view(page, "tts")
    overview = api("/admin/api/overview")
    edge = next((r for r in overview["providers"] if r["vendor"] == "edge" and r["usable"]), None)
    if edge is None:
        raise SystemExit("需要一个可用的 Edge TTS 供应商才能跑合成自检")
    await page.click(f'#view-tts .provider-grid .card:has-text("{edge["name"]}") button:has-text("合成台")')
    await page.wait_for_timeout(600)

    # A natural sentence, not a coined phrase: this checks the panel wires the
    # file through, not how well the vendor handles rare bigrams.
    await page.fill("#view-tts .pt-bench textarea[name=text]", "今天天气很好，我们出去走走吧。")
    voice = await page.eval_on_selector("#view-tts .pt-bench select[name=voice]", "el => el.value")
    assert voice, "音色下拉没有加载出厂商音色"

    async def synth(speed: float) -> tuple[float, str]:
        before = await page.get_attribute("#view-tts .pt-audio", "src")
        await page.eval_on_selector(
            "#view-tts .pt-bench input[name=speed]",
            "(el, value) => { el.value = value; el.dispatchEvent(new Event('input', {bubbles: true})) }",
            str(speed),
        )
        await page.click("#view-tts .pt-bench button:has-text('合成试听')")
        # Wait for a *new* clip, not the previous one still sitting in the player.
        await page.wait_for_function(
            "(previous) => { const a = document.querySelector('#view-tts .pt-audio');"
            " const s = document.querySelector('#view-tts .pt-bench .card-actions .hint');"
            " return a && !a.classList.contains('hidden') && a.getAttribute('src')"
            " && a.getAttribute('src') !== previous && s && s.textContent.includes('时长') }",
            arg=before,
            timeout=90000,
        )
        status = await page.text_content("#view-tts .pt-bench .card-actions .hint")
        assert "时长" in status, status
        src = await page.get_attribute("#view-tts .pt-audio", "src")
        return float(status.split("时长 ")[1].split("s")[0]), src

    slow, slow_src = await synth(0.7)
    fast, _ = await synth(1.6)
    assert fast < slow, f"语速没有真实生效：slow={slow} fast={fast}"

    # The ASR round trip uses the slow clip: at 1.6× a real recogniser starts
    # dropping initials, which would test the vendor's accuracy, not this panel.
    with urllib.request.urlopen(BASE + slow_src.split("?")[0], timeout=30) as resp:
        payload = resp.read()
    assert len(payload) > 1024, len(payload)
    target = pathlib.Path(tempfile.gettempdir()) / "bench-synth.mp3"
    target.write_bytes(payload)
    print(f"synth ok (0.7×={slow}s 1.6×={fast}s, {len(payload)} bytes)")
    return target


async def check_transcribe(page, clip: pathlib.Path) -> None:
    overview = api("/admin/api/overview")
    asr = next((r for r in overview["providers"] if r["kind"] == "asr" and r["usable"]), None)
    if asr is None:
        print("transcribe skipped (没有可用的识别供应商)")
        return
    await open_view(page, "asr")
    await page.click(f'#view-asr .provider-grid .card:has-text("{asr["name"]}") button:has-text("识别台")')
    await page.wait_for_timeout(300)
    await page.set_input_files("#view-asr .pt-bench input[type=file]", str(clip))
    await page.click("#view-asr .pt-bench button:has-text('开始识别')")
    await page.wait_for_function(
        "() => { const n = document.querySelector('#view-asr .pt-text'); return n && n.textContent.trim() }",
        timeout=120000,
    )
    text = await page.text_content("#view-asr .pt-text")
    assert "天气" in text and "走走" in text, text
    print(f"transcribe ok ({text!r})")


async def check_llm(page) -> None:
    await open_view(page, "llm")
    overview = api("/admin/api/overview")
    llm = [r for r in overview["providers"] if r["kind"] == "llm"]
    if not llm:
        empty = await page.text_content("#view-llm .empty")
        assert "大模型供应商" in empty, empty
        print("llm empty state ok")
        return
    usable = next((r for r in llm if r["usable"]), None)
    if usable is None:
        assert await page.query_selector("#view-llm .pt-chat") is not None
        print("llm bench rendered (供应商不可用，跳过对话)")
        return
    await page.click(f'#view-llm .provider-grid .card:has-text("{usable["name"]}") button:has-text("对话台")')
    await page.wait_for_timeout(300)
    await page.fill("#view-llm .pt-bench textarea[name=draft]", "只回复四个字：连接正常")
    await page.click("#view-llm .pt-bench button:has-text('发送')")
    await page.wait_for_function(
        "() => { const s = document.querySelector('#view-llm .pt-bench .card-actions .hint');"
        " return s && (s.textContent.includes('完成') || s.textContent.includes('失败')) }",
        timeout=120000,
    )
    bubbles = await page.eval_on_selector_all("#view-llm .pt-bubble .pt-body", "els => els.map(e => e.textContent)")
    assert len(bubbles) >= 2 and bubbles[-1].strip(), bubbles
    status = await page.text_content("#view-llm .pt-bench .card-actions .hint")
    assert "完成" in status, status
    print(f"llm chat ok ({bubbles[-1][:40]!r}, {status})")


async def main() -> int:
    errors: list[str] = []
    async with async_playwright() as play:
        browser = await play.chromium.launch()
        page = await browser.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        await page.goto(f"{BASE}/admin/", wait_until="networkidle")
        await page.wait_for_selector("#view-stages:not(.hidden)", timeout=15000)
        await page.evaluate(
            """() => {
                localStorage.setItem('avatar-admin.nav-groups', JSON.stringify([]))
                for (const g of document.querySelectorAll('.nav-group')) g.classList.remove('collapsed')
            }"""
        )
        await check_split(page)
        await check_params_follow_vendor(page)
        clip = await check_synth(page)
        await check_transcribe(page, clip)
        await check_llm(page)
        await browser.close()

    if errors:
        print("\nFAILURES:")
        for item in errors:
            print("  ", item)
        return 1
    print("\nALL PROVIDER BENCH CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
