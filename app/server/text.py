"""Splits a reply into sentences and pulls [tags] out of them.

The backend speaks one sentence per clip, so tags written in a reply land on the
sentence they sit in:

    你好呀。[smile]今天想聊点什么？

`smile` becomes that sentence's expression, and any action tag becomes an action
the player runs as the sentence starts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

EXPRESSIONS = {"smile", "shy", "angry", "sad", "surprised", "neutral"}
ACTIONS = {"nod", "shake", "tilt", "hop", "shy"}

TAG = re.compile(r"\[([a-zA-Z_]+)\]")
END = "。！？!?；;\n"
ELLIPSIS = "…"
SOFT = "，,、"
MAX_CHARS = 42
MIN_CHARS = 6
OPEN_QUOTES = "「『“‘(\"'"
CLOSE_QUOTES = "」』”’)\"'"


@dataclass
class Segment:
    text: str
    expression: str | None = None
    actions: list[str] = field(default_factory=list)


def _close(buffer: str, expression: str | None, actions: list[str], out: list[Segment]) -> tuple[str, list[str]]:
    text = buffer.strip()
    if text:
        out.append(Segment(text, expression, list(dict.fromkeys(actions))))
    return "", []


def _flush(
    buffer: str,
    expression: str | None,
    actions: list[str],
    out: list[Segment],
    pending_expression: str | None,
    pending_actions: list[str],
    has_pending_expression: bool,
) -> tuple[str, str | None, list[str], str | None, list[str]]:
    """Close the sentence, then hand the tags written after it to the next one."""
    buffer, actions = _close(buffer, expression, actions, out)
    # An expression stays on her face until another tag changes it; only the
    # actions are per-sentence.
    if has_pending_expression:
        expression = pending_expression
    actions = list(pending_actions)
    return buffer, expression, actions, None, []


def split(text: str) -> list[Segment]:
    """Sentences with their tags; unknown tags stay as literal text."""
    out: list[Segment] = []
    buffer = ""
    expression: str | None = None
    actions: list[str] = []
    depth = 0
    pending_expression: str | None = None
    pending_actions: list[str] = []
    has_pending_expression = False
    i = 0
    while i < len(text):
        char = text[i]
        if char == "[":
            match = TAG.match(text, i)
            if match:
                name = match.group(1).lower()
                if name in EXPRESSIONS:
                    value = None if name == "neutral" else name
                    if buffer.strip():
                        pending_expression = value
                        has_pending_expression = True
                    else:
                        expression = value
                    i = match.end()
                    continue
                if name in ACTIONS:
                    if buffer.strip():
                        pending_actions.append(name)
                    else:
                        actions.append(name)
                    i = match.end()
                    continue
        if char in OPEN_QUOTES:
            depth += 1
        elif char in CLOSE_QUOTES and depth > 0:
            depth -= 1
        buffer += char
        i += 1
        # An ellipsis is a pause inside a sentence ("嗯……我想想"), not a full
        # stop: only break on it when the clause is already long enough.
        if char == ELLIPSIS:
            while i < len(text) and text[i] == ELLIPSIS:
                buffer += text[i]
                i += 1
            if depth == 0 and len(buffer.strip()) >= MAX_CHARS:
                buffer, expression, actions, pending_expression, pending_actions = _flush(
                    buffer, expression, actions, out, pending_expression, pending_actions, has_pending_expression
                )
                has_pending_expression = False
            continue
        if char in END and depth == 0:
            # "关于「我叫小明。」，我…" — the stop belongs to the quote, and a
            # fragment like "」，" is not something she should say on its own.
            closed_quote = False
            while i < len(text) and text[i] in CLOSE_QUOTES:
                buffer += text[i]
                i += 1
                closed_quote = True
            if closed_quote and len(buffer.strip()) < MIN_CHARS and i < len(text):
                continue
            buffer, expression, actions, pending_expression, pending_actions = _flush(
                buffer, expression, actions, out, pending_expression, pending_actions, has_pending_expression
            )
            has_pending_expression = False
        elif char in SOFT and len(buffer) >= MAX_CHARS:
            buffer, expression, actions, pending_expression, pending_actions = _flush(
                buffer, expression, actions, out, pending_expression, pending_actions, has_pending_expression
            )
            has_pending_expression = False
    _close(buffer, expression, actions, out)
    return out


def strip_tags(text: str) -> str:
    return TAG.sub("", text).strip()
