"""B 组：角色生命感。

服务端权威层：时间、主动事件、存在状态、情绪、主动说话的策略闸门。
页面负责表现（待机节拍、视线、摄像头本地检测），这里只决定「该不该说话」。

设计约束：

* 主动说话只能进 utterance 队列尾部，绝不打断当前发言。
* 所有主动行为受 `life.enabled` 和 `life.proactive.enabled` 双重开关控制。
* 状态写 `var/life-state.json`，原子替换，损坏时回基线而不是让服务起不来。
* 本模块只用标准库，方便单测；FastAPI 的接线在 `app.py`。
"""

from __future__ import annotations

import asyncio
import copy
import datetime as dt
import json
import math
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Callable


DEFAULT_BEATS: list[dict[str, Any]] = [
    {
        "id": "glance-left",
        "kind": "gaze",
        "target": [-0.55, 0.15],
        "weight": 3,
        "holdMs": 1400,
        "minGapMs": 18000,
        "enabled": True,
    },
    {
        "id": "glance-right",
        "kind": "gaze",
        "target": [0.55, 0.12],
        "weight": 3,
        "holdMs": 1400,
        "minGapMs": 18000,
        "enabled": True,
    },
    {
        "id": "soft-blink",
        "kind": "blink",
        "target": None,
        "weight": 2,
        "holdMs": 0,
        "minGapMs": 12000,
        "enabled": True,
    },
]


DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "idle": {
        "enabled": True,
        "meanGapMs": 26000,
        "minGapMs": 9000,
        "quietAfterSpeechMs": 6000,
        "awayAfterMs": 300000,
        "beats": DEFAULT_BEATS,
    },
    "proactive": {
        "enabled": False,
        "quietHours": {"start": "22:30", "end": "08:00"},
        "hourlyCap": 4,
        "minGapMs": 60000,
        "maxWaitMs": 8000,
        "userActiveWindowMs": 15000,
        "idleNudge": {
            "enabled": True,
            "afterMinutes": 45,
            "minGapMs": 2700000,
            "template": "坐久啦，起来喝口水、活动一下吧。",
        },
        "reminders": [],
        "templates": {
            "task.completed": "{title} 已经完成啦。",
            "task.failed": "{title} 卡住了，我停在 {step}。",
            "presence.enter": "你回来啦。",
            "custom": "{text}",
        },
        "expressions": {
            "task.completed": "smile",
            "task.failed": "sad",
            "presence.enter": "smile",
        },
        "actions": {
            "task.completed": ["nod"],
            "task.failed": ["shake"],
            "presence.enter": ["nod"],
        },
    },
    "presence": {
        "enabled": False,
        "source": "off",
        "enterDelayMs": 1200,
        "leaveDelayMs": 30000,
        "dozeAfterMs": 300000,
        "greetAfterMs": 600000,
        "camera": {"deviceId": None, "minConfidence": 0.55},
        "sensor": {"url": "", "token": ""},
    },
    "attention": {
        "enabled": True,
        "source": "pointer",
        "gain": 0.85,
        "deadZone": 0.08,
        "holdMs": 2200,
        "lookAwayMs": 12000,
        "maxYaw": 0.9,
    },
    "mood": {
        "enabled": False,
        "baseline": {"valence": 0.15, "energy": 0.6, "affinity": 0.2},
        "decayHours": 12,
    },
}


def default_life() -> dict[str, Any]:
    return copy.deepcopy(DEFAULTS)


def merge_life(base: dict[str, Any] | None, patch: dict[str, Any] | None) -> dict[str, Any]:
    """Recursive merge used by the admin PATCH and by store defaults."""
    merged = copy.deepcopy(base or {})
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_life(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _parse_hm(value: Any) -> int | None:
    if not isinstance(value, str) or ":" not in value:
        return None
    try:
        hour, minute = value.split(":", 1)
        return max(0, min(23, int(hour))) * 60 + max(0, min(59, int(minute)))
    except (TypeError, ValueError):
        return None


def in_quiet_hours(now: dt.datetime, window: dict[str, Any] | None) -> bool:
    if not isinstance(window, dict):
        return False
    start = _parse_hm(window.get("start"))
    end = _parse_hm(window.get("end"))
    if start is None or end is None or start == end:
        return False
    current = now.hour * 60 + now.minute
    if start < end:
        return start <= current < end
    return current >= start or current < end


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def blank_state(stage_id: str, life: dict[str, Any] | None = None) -> dict[str, Any]:
    baseline = ((life or DEFAULTS).get("mood") or {}).get("baseline") or {}
    now = time.time()
    return {
        "stageId": stage_id,
        "lastActivityAt": now,
        "lastSpokenAt": 0.0,
        "presence": {
            "present": False,
            "since": now,
            "absentSince": now,
            "source": "unknown",
            "x": None,
        },
        "mood": {
            "valence": float(baseline.get("valence", 0.15)),
            "energy": float(baseline.get("energy", 0.6)),
            "affinity": float(baseline.get("affinity", 0.2)),
            "updatedAt": now,
        },
        "lastFired": {},
        "hourly": {"bucket": -1, "count": 0},
        "seen": [],
        "events": [],
        "revision": 0,
    }


def _normalize_state(stage_id: str, raw: Any, life: dict[str, Any] | None) -> dict[str, Any]:
    state = blank_state(stage_id, life)
    if not isinstance(raw, dict):
        return state
    for key, value in raw.items():
        if key in ("mood", "presence") and isinstance(value, dict):
            state[key].update(value)
        elif key in ("lastFired",) and isinstance(value, dict):
            state[key] = dict(value)
        elif key in ("hourly",) and isinstance(value, dict):
            state[key].update(value)
        elif key in ("seen", "events") and isinstance(value, list):
            state[key] = value[-40:]
        else:
            state[key] = value
    state["stageId"] = stage_id
    return state


EMOTION_WORDS: dict[str, tuple[list[str], float, float, float]] = {
    "happy": (["开心", "高兴", "太好了", "谢谢", "喜欢", "棒", "赞", "哈哈", "好玩"], 0.04, 0.01, 0.003),
    "sad": (["难过", "伤心", "累", "哭", "失落", "孤独"], -0.01, -0.02, 0.005),
    "angry": (["生气", "烦", "讨厌", "气死", "滚", "闭嘴"], -0.05, -0.02, -0.001),
    "anxious": (["着急", "急", "担心", "害怕", "紧张", "快点"], -0.02, -0.01, 0.002),
}


def detect_emotion(text_value: str) -> str:
    text_value = (text_value or "").lower()
    for name, (words, *_rest) in EMOTION_WORDS.items():
        if any(word in text_value for word in words):
            return name
    return "neutral"


class LifePolicy:
    """One decision: may this event speak now, and if not, why?"""

    def __init__(
        self,
        config: dict[str, Any],
        state: dict[str, Any],
        *,
        now: float | None = None,
        pages: int = 1,
        busy: bool = False,
        force: bool = False,
    ) -> None:
        self.config = config or {}
        self.state = state
        self.now = time.time() if now is None else now
        self.pages = pages
        self.busy = busy
        self.force = force

    def check(self, event: str, payload: dict[str, Any] | None = None) -> tuple[bool, str]:
        payload = payload or {}
        if not self.config.get("enabled", True):
            return False, "disabled"
        if event == "presence.leave":
            return False, "silent_event"

        proactive = self.config.get("proactive") or {}
        if event == "presence.enter":
            presence = self.config.get("presence") or {}
            if not presence.get("enabled"):
                return False, "presence_disabled"
            absent = self.now - float(self.state.get("presence", {}).get("absentSince", 0))
            if absent < float(presence.get("greetAfterMs", 600000)):
                return False, "recent_presence"
        else:
            if not proactive.get("enabled"):
                return False, "proactive_disabled"

        if event == "idle.nudge":
            nudge = proactive.get("idleNudge") or {}
            if not nudge.get("enabled", True):
                return False, "nudge_disabled"

        if event in ("idle.nudge", "clock.reminder"):
            if self.now - float(self.state.get("lastActivityAt", 0)) < float(
                proactive.get("userActiveWindowMs", 15000)
            ):
                return False, "user_active"

        # 配置类原因先于运行时原因暴露，否则「主动没开」「勿扰」会被
        # 「没人在看」盖住，管理台预演就只剩 no_pages 一种答案。
        if not self.force and in_quiet_hours(dt.datetime.now(), proactive.get("quietHours")):
            return False, "quiet_hours"

        if self.pages <= 0:
            return False, "no_pages"
        if self.busy:
            return False, "busy"

        if not self.force:
            event_id = payload.get("eventId")
            if event_id and event_id in (self.state.get("seen") or []):
                return False, "duplicate"
            last = float((self.state.get("lastFired") or {}).get(event) or 0)
            if self.now - last < float(proactive.get("minGapMs", 60000)):
                return False, "cooldown"
            bucket = int(self.now // 3600)
            hourly = self.state.get("hourly") or {}
            if int(hourly.get("bucket", -1)) == bucket and int(hourly.get("count", 0)) >= int(
                proactive.get("hourlyCap", 4)
            ):
                return False, "hourly_cap"
        return True, "ok"


def render_template(template: str, payload: dict[str, Any]) -> str:
    text_value = template or ""
    for key, value in (payload or {}).items():
        text_value = text_value.replace("{" + str(key) + "}", str(value))
    # Unknown placeholders would be read aloud; drop them instead.
    while "{" in text_value and "}" in text_value:
        start = text_value.find("{")
        end = text_value.find("}", start)
        if end < 0:
            break
        text_value = text_value[:start] + text_value[end + 1 :]
    return " ".join(text_value.split())


class LifeEngine:
    """Per-process authority for proactive speech and long-lived state."""

    def __init__(
        self,
        path: Path,
        *,
        config_for: Callable[[str], dict[str, Any] | None],
        stages_for: Callable[[], dict[str, dict[str, Any]]],
        speak: Callable[[str, str, dict[str, Any]], Awaitable[bool]],
        pages_for: Callable[[str], int],
        busy_for: Callable[[str], bool],
        interval: float = 5.0,
    ) -> None:
        self.path = Path(path)
        self.config_for = config_for
        self.stages_for = stages_for
        self.speak = speak
        self.pages_for = pages_for
        self.busy_for = busy_for
        self.interval = interval
        self._states: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._dirty = False
        self._load()

    # ---- io ----

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(raw, dict):
            return
        for stage_id, value in raw.items():
            config = self.config_for(stage_id) or {}
            self._states[stage_id] = _normalize_state(stage_id, value, config.get("life"))

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._states, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)
        self._dirty = False

    # ---- lifecycle ----

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if self._dirty:
            self._save()

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                # One bad stage must not stop the clock for the others.
                pass
            await asyncio.sleep(self.interval)

    # ---- state ----

    def _state(self, stage_id: str) -> dict[str, Any]:
        state = self._states.get(stage_id)
        if state is None:
            config = self.config_for(stage_id) or {}
            state = blank_state(stage_id, config.get("life"))
            self._states[stage_id] = state
            self._dirty = True
        return state

    def state(self, stage_id: str) -> dict[str, Any]:
        return copy.deepcopy(self._state(stage_id))

    def reset(self, stage_id: str) -> dict[str, Any]:
        config = self.config_for(stage_id) or {}
        state = blank_state(stage_id, config.get("life"))
        self._states[stage_id] = state
        self._dirty = True
        return copy.deepcopy(state)

    def forget(self, stage_id: str) -> None:
        """Drop a deleted stage's state so `life-state.json` does not grow forever."""
        if self._states.pop(stage_id, None) is not None:
            self._dirty = True

    def _record(self, state: dict[str, Any], event: str, ok: bool, reason: str, text_value: str) -> None:
        state.setdefault("events", []).append(
            {
                "at": time.time(),
                "event": event,
                "ok": ok,
                "reason": reason,
                "text": text_value,
            }
        )
        state["events"] = state["events"][-40:]
        state["revision"] = int(state.get("revision", 0)) + 1
        self._dirty = True

    # ---- mood ----

    def _decay_mood(self, state: dict[str, Any], config: dict[str, Any], now: float) -> None:
        mood_cfg = config.get("mood") or {}
        if not mood_cfg.get("enabled"):
            return
        mood = state.get("mood") or {}
        updated = float(mood.get("updatedAt", now))
        hours = min(24 * 14, max(0.0, (now - updated) / 3600.0))
        if hours <= 0:
            return
        baseline = mood_cfg.get("baseline") or {}
        decay = max(0.5, float(mood_cfg.get("decayHours", 12)))
        factor = math.exp(-hours / decay)
        for key in ("valence", "energy"):
            base = float(baseline.get(key, mood.get(key, 0)))
            mood[key] = base + (float(mood.get(key, base)) - base) * factor
        slow = math.exp(-hours / (decay * 8))
        base = float(baseline.get("affinity", mood.get("affinity", 0)))
        mood["affinity"] = base + (float(mood.get("affinity", base)) - base) * slow
        mood["updatedAt"] = now
        state["mood"] = mood
        self._dirty = True

    def observe_turn(self, stage_id: str, user_text: str, reply_text: str = "") -> dict[str, Any]:
        """One update per conversation turn, not per token."""
        config = self.config_for(stage_id) or {}
        life = config.get("life") or {}
        mood_cfg = life.get("mood") or {}
        state = self._state(stage_id)
        state["lastActivityAt"] = time.time()
        if not mood_cfg.get("enabled"):
            return copy.deepcopy(state.get("mood") or {})
        emotion = detect_emotion(user_text)
        deltas = EMOTION_WORDS.get(emotion)
        if deltas is not None:
            _name, dv, de, da = deltas
            mood = state.get("mood") or {}
            mood["valence"] = _clamp(float(mood.get("valence", 0)) + dv, -1, 1)
            mood["energy"] = _clamp(float(mood.get("energy", 0.5)) + de, 0, 1)
            mood["affinity"] = _clamp(float(mood.get("affinity", 0)) + da, 0, 1)
            mood["updatedAt"] = time.time()
            state["mood"] = mood
            self._dirty = True
        return copy.deepcopy(state.get("mood") or {})

    def mood_line(self, stage_id: str) -> str | None:
        config = self.config_for(stage_id) or {}
        life = config.get("life") or {}
        if not (life.get("mood") or {}).get("enabled"):
            return None
        mood = self._state(stage_id).get("mood") or {}
        valence = float(mood.get("valence", 0))
        energy = float(mood.get("energy", 0.5))
        tone = "心情很好" if valence > 0.35 else "有点低落" if valence < -0.25 else "心情平稳"
        vigour = "精力充沛" if energy > 0.7 else "有点累" if energy < 0.35 else "精力一般"
        return f"你现在的状态：{tone}，{vigour}。保持自然，不要提这些数值。"

    # ---- activity / presence ----

    async def activity(self, stage_id: str, kind: str = "pointer") -> None:
        state = self._state(stage_id)
        state["lastActivityAt"] = time.time()
        self._dirty = True
        config = self.config_for(stage_id) or {}
        presence = (config.get("life") or {}).get("presence") or {}
        if (
            kind in ("pointer", "keyboard", "voice")
            and presence.get("enabled")
            and presence.get("source") == "activity"
            and not state.get("presence", {}).get("present")
        ):
            await self.presence(stage_id, True, "activity")

    async def presence(
        self,
        stage_id: str,
        present: bool,
        source: str = "activity",
        x: float | None = None,
    ) -> None:
        state = self._state(stage_id)
        previous = state.get("presence") or {}
        was = bool(previous.get("present"))
        now = time.time()
        if present:
            absent_since = float(previous.get("absentSince", now)) if not was else now
            state["presence"] = {
                "present": True,
                "since": now if not was else previous.get("since", now),
                "absentSince": absent_since,
                "source": source,
                "x": x,
            }
            state["lastActivityAt"] = now
            self._dirty = True
            if not was:
                await self.notify(stage_id, "presence.enter", {"source": source, "x": x})
        else:
            state["presence"] = {
                "present": False,
                "since": now,
                "absentSince": now,
                "source": source,
                "x": None,
            }
            self._dirty = True
            if was:
                await self.notify(stage_id, "presence.leave", {"source": source})

    # ---- proactive ----

    def _template_for(self, event: str, payload: dict[str, Any], config: dict[str, Any]) -> str:
        proactive = config.get("proactive") or {}
        templates = proactive.get("templates") or {}
        template = templates.get(event)
        if event == "clock.reminder":
            reminder_id = payload.get("reminderId")
            for item in proactive.get("reminders") or []:
                if isinstance(item, dict) and item.get("id") == reminder_id:
                    template = item.get("template") or template
                    break
        if not template:
            template = DEFAULTS["proactive"]["templates"].get(event, "{text}")
        return render_template(str(template), payload)

    def _meta_for(self, event: str, config: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        proactive = config.get("proactive") or {}
        expressions = proactive.get("expressions") or {}
        actions = proactive.get("actions") or {}
        expression = payload.get("expression") or expressions.get(event)
        action_list = payload.get("actions")
        if action_list is None:
            action_list = actions.get(event) or []
        return {
            "event": event,
            "expression": expression,
            "actions": [str(item) for item in action_list if item],
        }

    async def notify(
        self,
        stage_id: str,
        event: str,
        payload: dict[str, Any] | None = None,
        *,
        force: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        payload = dict(payload or {})
        config = self.config_for(stage_id)
        if not config:
            return {"ok": False, "reason": "no_stage", "text": ""}
        life = config.get("life") or {}
        state = self._state(stage_id)
        text_value = self._template_for(event, payload, life)

        def decide() -> tuple[bool, str]:
            # 预演时没有页面在线是常态，用 1 个假想页面 + 非忙状态，
            # 否则开关/勿扰这类真正的配置问题会被 no_pages 盖住。
            pages = max(1, self.pages_for(stage_id)) if dry_run else self.pages_for(stage_id)
            policy = LifePolicy(
                life,
                state,
                pages=pages,
                busy=False if dry_run else self.busy_for(stage_id),
                force=force,
            )
            return policy.check(event, payload)

        ok, reason = decide()
        max_wait = int((life.get("proactive") or {}).get("maxWaitMs", 8000))
        if reason == "busy" and max_wait > 0 and not dry_run:
            deadline = time.time() + max_wait / 1000.0
            while time.time() < deadline:
                await asyncio.sleep(0.25)
                ok, reason = decide()
                if reason != "busy":
                    break

        if dry_run or not ok:
            self._record(state, event, ok, reason, text_value)
            return {"ok": ok, "reason": reason, "text": text_value, "dryRun": dry_run}

        event_id = payload.get("eventId")
        if event_id:
            state.setdefault("seen", []).append(str(event_id))
            state["seen"] = state["seen"][-40:]

        meta = self._meta_for(event, life, payload)
        spoken = await self.speak(stage_id, text_value, meta)
        now = time.time()
        if spoken:
            state["lastSpokenAt"] = now
            state.setdefault("lastFired", {})[event] = now
            bucket = int(now // 3600)
            hourly = state.get("hourly") or {}
            if int(hourly.get("bucket", -1)) != bucket:
                hourly = {"bucket": bucket, "count": 0}
            hourly["count"] = int(hourly.get("count", 0)) + 1
            state["hourly"] = hourly
        self._record(state, event, spoken, "spoken" if spoken else "speak_failed", text_value)
        return {"ok": spoken, "reason": "spoken" if spoken else "speak_failed", "text": text_value}

    async def tick(self) -> None:
        now = time.time()
        clock = dt.datetime.now()
        for stage_id, record in list(self.stages_for().items()):
            # 老舞台可能没落盘 life 段，必须走 config_for 拿到合并后的默认值，
            # 否则情绪衰减、存在超时、定时提醒永远不会生效。
            config = self.config_for(stage_id) or (record if isinstance(record, dict) else {})
            life = config.get("life") or {}
            if not life.get("enabled", True):
                continue
            state = self._state(stage_id)
            self._decay_mood(state, life, now)

            presence_cfg = life.get("presence") or {}
            if presence_cfg.get("enabled") and state.get("presence", {}).get("present"):
                if now - float(state.get("lastActivityAt", now)) > float(
                    presence_cfg.get("leaveDelayMs", 30000)
                ) / 1000.0:
                    await self.presence(stage_id, False, "timeout")

            proactive = life.get("proactive") or {}
            if not proactive.get("enabled"):
                continue
            nudge = proactive.get("idleNudge") or {}
            if nudge.get("enabled", True):
                idle_for = now - float(state.get("lastActivityAt", now))
                if idle_for >= float(nudge.get("afterMinutes", 45)) * 60:
                    if now - float((state.get("lastFired") or {}).get("idle.nudge", 0)) >= float(
                        nudge.get("minGapMs", 2700000)
                    ) / 1000.0:
                        await self.notify(stage_id, "idle.nudge", {})

            for reminder in proactive.get("reminders") or []:
                if not isinstance(reminder, dict) or not reminder.get("enabled", True):
                    continue
                at = _parse_hm(reminder.get("at"))
                if at is None:
                    continue
                days = reminder.get("days")
                if isinstance(days, list) and days and clock.isoweekday() not in [int(d) for d in days]:
                    continue
                due = clock.replace(hour=at // 60, minute=at % 60, second=0, microsecond=0)
                if clock < due or (clock - due).total_seconds() > 300:
                    continue
                fired = float((state.get("lastFired") or {}).get("clock.reminder", 0))
                if fired >= due.timestamp():
                    continue
                await self.notify(
                    stage_id,
                    "clock.reminder",
                    {
                        "reminderId": reminder.get("id"),
                        "title": reminder.get("title") or "提醒",
                        "eventId": f"reminder:{reminder.get('id')}:{due.date().isoformat()}",
                    },
                )

        if self._dirty:
            self._save()
