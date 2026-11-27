"""B 组生命感自检：策略闸门、预演、tick 配置合并、状态持久化。

纯内存，不起服务、不需要 key：

    .\\.venv\\Scripts\\python.exe -X utf8 tests\\life_policy.py

覆盖几个曾经踩过的坑：

1. 预演（dryRun）时没有页面在线是常态，不能因此盖掉「主动没开」「勿扰」这些
   真正的配置原因，否则管理台的预演永远只显示 no_pages。
2. 真实播报没有页面时必须仍然拦在 no_pages，预演不能把这个闸门一起关掉。
3. 老舞台的记录里可能没有 life 子树，tick 必须走 config_for 拿默认值，
   否则情绪衰减、存在超时和定时提醒对这些舞台永远不生效。
4. 状态要能跨重启恢复，损坏的 state 文件要回基线而不是让服务起不来。
5. 删舞台要把它的状态一起删掉，否则 life-state.json 只增不减。
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import sys
import tempfile
from pathlib import Path

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import life


def policy_reason(config: dict, state: dict, event: str = "task.completed", **kwargs) -> str:
    return life.LifePolicy(config, state, **kwargs).check(event, kwargs.pop("payload", None))[1]


def check_policy_order() -> None:
    base = life.default_life()
    state = life.blank_state("t", base)
    off = {**base, "proactive": {**base["proactive"], "enabled": False}}
    quiet = {
        **base,
        "proactive": {
            **base["proactive"],
            "enabled": True,
            "quietHours": {"start": "00:00", "end": "23:59"},
        },
    }
    on = {
        **base,
        "proactive": {
            **base["proactive"],
            "enabled": True,
            "quietHours": {"start": "00:00", "end": "00:00"},
        },
    }

    # Config problems win over "nobody is watching" — this is what the admin
    # dry run relies on.
    assert policy_reason(off, state, pages=1) == "proactive_disabled"
    assert policy_reason(off, state, pages=0) == "proactive_disabled"
    assert policy_reason(quiet, state, pages=1) == "quiet_hours"
    assert policy_reason(quiet, state, pages=0) == "quiet_hours"

    # The live path still refuses to talk to an empty room.
    assert policy_reason(on, state, pages=0) == "no_pages"
    assert policy_reason(on, state, pages=1, busy=True) == "busy"
    assert policy_reason(on, state, pages=1) == "ok"

    # Duplicate events and the per-type cooldown survive the reordering.
    seen = {**state, "seen": ["dup-1"]}
    assert life.LifePolicy(on, seen, pages=1).check("task.completed", {"eventId": "dup-1"})[1] == "duplicate"
    cooled = {**state, "lastFired": {"task.completed": life.time.time()}}
    assert policy_reason(on, cooled, pages=1) == "cooldown"
    capped = {**state, "hourly": {"bucket": int(life.time.time() // 3600), "count": 4}}
    assert policy_reason(on, capped, pages=1) == "hourly_cap"

    # A master switch beats everything.
    assert policy_reason({**on, "enabled": False}, state, pages=1) == "disabled"
    print("policy order ok")


def check_dry_run() -> None:
    """dry_run must fake a page and a quiet queue, not the config."""
    base = life.default_life()
    config = {**base, "proactive": {**base["proactive"], "enabled": True,
                                    "quietHours": {"start": "00:00", "end": "00:00"}}}
    spoken: list[str] = []

    async def speak(stage_id: str, text_value: str, meta: dict) -> bool:
        spoken.append(text_value)
        return True

    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = life.LifeEngine(
                Path(tmp) / "life-state.json",
                config_for=lambda stage_id: {"id": stage_id, "life": config},
                stages_for=lambda: {stage_id: {"id": stage_id, "life": config}},
                speak=speak,
                pages_for=lambda stage_id: 0,
                busy_for=lambda stage_id: True,
            )
            dry = await engine.notify("t", "task.completed", {"title": "周报"}, dry_run=True)
            assert dry["ok"] and dry["reason"] == "ok", dry
            assert not spoken, "dry run must never speak"

            live = await engine.notify("t", "task.completed", {"title": "周报"})
            assert not live["ok"] and live["reason"] == "no_pages", live

            # Offline dry runs still report the real config reason.
            off = {**config, "proactive": {**config["proactive"], "enabled": False}}
            engine_off = life.LifeEngine(
                Path(tmp) / "off.json",
                config_for=lambda stage_id: {"id": stage_id, "life": off},
                stages_for=lambda: {},
                speak=speak,
                pages_for=lambda stage_id: 0,
                busy_for=lambda stage_id: False,
            )
            blocked = await engine_off.notify("t", "task.completed", {"title": "周报"}, dry_run=True)
            assert blocked["reason"] == "proactive_disabled", blocked

    asyncio.run(run())
    print("dry run ok")


def check_tick_merges_defaults() -> None:
    """tick must read `config_for` (merged), not the raw record.

    `store.stages()` returns the records as saved; only `store.stage()` merges
    the defaults in. An old stage therefore has no `life` key in the dict tick
    iterates, and reading that dict directly skipped mood decay, presence
    timeout and clock reminders for exactly the stages that never opened the
    life page.
    """
    stale = life.blank_state("legacy")
    stale["mood"] = {"valence": 0.95, "energy": 0.95, "affinity": 0.9,
                     "updatedAt": life.time.time() - 3600 * 30}
    merged = life.default_life()
    merged["mood"]["enabled"] = True

    async def speak(stage_id: str, text_value: str, meta: dict) -> bool:
        return True

    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "life-state.json"
            path.write_text(life.json.dumps({"legacy": stale}), encoding="utf-8")
            raw = {"id": "legacy", "modelId": "haru"}  # what store.stages() returns
            engine = life.LifeEngine(
                path,
                # store.stage() merges the defaults in, so `life` is present here.
                config_for=lambda stage_id: {**raw, "life": merged},
                stages_for=lambda: {"legacy": raw},
                speak=speak,
                pages_for=lambda stage_id: 0,
                busy_for=lambda stage_id: False,
            )
            before = engine.state("legacy")["mood"]["valence"]
            await engine.tick()
            after = engine.state("legacy")["mood"]["valence"]
            assert after < before, (before, after)
            assert after > 0.15, "decay should ease toward baseline, not snap"

    asyncio.run(run())
    print("tick defaults ok")


def check_state_survives_restart() -> None:
    """`var/life-state.json` is the promise that a restart keeps her mood."""
    config = life.default_life()
    config["mood"]["enabled"] = True
    config["proactive"]["enabled"] = True
    config["proactive"]["quietHours"] = {"start": "00:00", "end": "00:00"}

    async def speak(stage_id: str, text_value: str, meta: dict) -> bool:
        return True

    def build(path: Path) -> life.LifeEngine:
        return life.LifeEngine(
            path,
            config_for=lambda stage_id: {"id": stage_id, "life": config},
            stages_for=lambda: {},
            speak=speak,
            pages_for=lambda stage_id: 1,
            busy_for=lambda stage_id: False,
        )

    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "life-state.json"
            engine = build(path)
            mood = engine.observe_turn("t", "太好了，谢谢你！")
            assert mood["valence"] > 0.15, mood
            await engine.notify("t", "task.completed", {"title": "周报", "eventId": "persist-1"})
            await engine.stop()  # flushes the dirty state to disk

            # A fresh process: only the file carries the state forward.
            restarted = build(path)
            restored = restarted.state("t")
            assert abs(restored["mood"]["valence"] - mood["valence"]) < 1e-6, restored["mood"]
            assert "persist-1" in restored["seen"], restored["seen"]
            assert restored["lastFired"].get("task.completed"), restored["lastFired"]

            # And a duplicate still loses after the restart.
            again = await restarted.notify("t", "task.completed",
                                          {"title": "周报", "eventId": "persist-1"})
            assert again["reason"] == "duplicate", again

            # A corrupted file must fall back to a blank state, not crash.
            path.write_text("{not json", encoding="utf-8")
            safe = build(path)
            assert safe.state("t")["mood"]["valence"] == config["mood"]["baseline"]["valence"]

    asyncio.run(run())
    print("state persistence ok")


def check_forget_drops_state() -> None:
    """Deleting a stage must not leave an orphan in `var/life-state.json`."""
    config = life.default_life()

    async def speak(stage_id: str, text_value: str, meta: dict) -> bool:
        return True

    async def run() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "life-state.json"
            engine = life.LifeEngine(
                path,
                config_for=lambda stage_id: {"id": stage_id, "life": config},
                stages_for=lambda: {},
                speak=speak,
                pages_for=lambda stage_id: 0,
                busy_for=lambda stage_id: False,
            )
            engine.state("gone")
            # Merely touching a state does not write; stop() is what flushes.
            assert "gone" not in (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})
            engine.forget("gone")
            await engine.stop()
            saved = json.loads(path.read_text(encoding="utf-8"))
            assert "gone" not in saved, saved

    asyncio.run(run())
    print("forget ok")


def main() -> None:
    check_policy_order()
    check_dry_run()
    check_tick_merges_defaults()
    check_state_survives_restart()
    check_forget_drops_state()
    print("ALL LIFE CHECKS PASSED")


if __name__ == "__main__":
    main()
