"""Keyword/event rules: "when the user says X, do Y" without touching code.

A rule fires before the model does, so an operator can hard-wire a greeting,
a product pitch, or a refusal, and keep the LLM for everything else.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

MATCH_MODES = ("contains", "exact", "prefix")


@dataclass
class Rule:
    id: str
    name: str
    keywords: list[str] = field(default_factory=list)
    match: str = "contains"
    reply: str = ""
    expression: str | None = None
    actions: list[str] = field(default_factory=list)
    cooldown: float = 0.0
    priority: int = 0
    enabled: bool = True
    last_fired: float = 0.0

    def matches(self, text_value: str) -> bool:
        haystack = text_value.strip().lower()
        if not haystack:
            return False
        for keyword in self.keywords:
            needle = keyword.strip().lower()
            if not needle:
                continue
            if self.match == "exact" and haystack == needle:
                return True
            if self.match == "prefix" and haystack.startswith(needle):
                return True
            if self.match == "contains" and needle in haystack:
                return True
        return False

    def ready(self, now: float | None = None) -> bool:
        if not self.enabled:
            return False
        if not self.cooldown:
            return True
        return (now or time.time()) - self.last_fired >= self.cooldown


class RuleBook:
    """Ordered rules; the first match wins so priority is explicit."""

    def __init__(self) -> None:
        self.rules: list[Rule] = []

    def replace(self, records: list[dict[str, Any]]) -> None:
        self.rules = [self._parse(record) for record in records]
        self.rules.sort(key=lambda rule: rule.priority, reverse=True)

    def _parse(self, record: dict[str, Any]) -> Rule:
        keywords = record.get("keywords") or []
        if isinstance(keywords, str):
            keywords = [part.strip() for part in keywords.replace("，", ",").split(",") if part.strip()]
        return Rule(
            id=str(record.get("id") or ""),
            name=str(record.get("name") or "未命名规则"),
            keywords=[str(word) for word in keywords],
            match=str(record.get("match") or "contains"),
            reply=str(record.get("reply") or ""),
            expression=record.get("expression") or None,
            actions=[str(item) for item in record.get("actions") or []],
            cooldown=float(record.get("cooldown") or 0),
            priority=int(record.get("priority") or 0),
            enabled=bool(record.get("enabled", True)),
            last_fired=float(record.get("lastFired") or 0),
        )

    def match(self, text_value: str) -> Rule | None:
        now = time.time()
        for rule in self.rules:
            if rule.ready(now) and rule.matches(text_value):
                rule.last_fired = now
                return rule
        return None
