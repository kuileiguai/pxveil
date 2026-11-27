"""One stage: a queue of utterances and the state a business process needs.

An utterance is one thing she says: its text, its audio, its expression and its
cues. The stage plays them one at a time and reports what it did, so a caller can
wait for "she finished sentence 3" instead of guessing with a timer.

Status flow:  queued -> speaking -> ended
                         -> failed | canceled
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class Utterance:
    id: str
    text: str
    audio_url: str | None = None
    duration: float = 0.0
    expression: str | None = None
    actions: list[str] = field(default_factory=list)
    cues: list[dict[str, Any]] = field(default_factory=list)
    priority: str = "queue"
    source: str = "api"
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    ended_at: float | None = None
    error: str | None = None

    def event(self, kind: str, **extra: Any) -> dict[str, Any]:
        payload = {
            "type": kind,
            "utteranceId": self.id,
            "text": self.text,
            "status": self.status,
            "audioUrl": self.audio_url,
            "duration": round(self.duration, 3),
            "expression": self.expression,
            "actions": self.actions,
            "cues": self.cues,
        }
        payload.update(extra)
        return payload

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "audioUrl": self.audio_url,
            "duration": round(self.duration, 3),
            "expression": self.expression,
            "actions": self.actions,
            "cues": self.cues,
            "priority": self.priority,
            "source": self.source,
            "status": self.status,
            "createdAt": self.created_at,
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "error": self.error,
        }


EventSink = Callable[[dict[str, Any]], Awaitable[None]]


class Stage:
    """The queue, the current utterance, and the waiters."""

    def __init__(self, stage_id: str, emit: EventSink):
        self.id = stage_id
        self._sink = emit
        self._subscribers: list[EventSink] = []
        self.current: Utterance | None = None
        self.queue: list[Utterance] = []
        self.history: list[Utterance] = []
        self._task: asyncio.Task | None = None
        self._waiters: dict[str, asyncio.Future] = {}
        self._done = asyncio.Event()

    async def emit(self, event: dict[str, Any]) -> None:
        """Fan out to the pages plus every extra subscriber (SSE, webhooks).

        A subscriber must never be able to take the stage's voice away from the
        browser, so each one is called independently and failures are contained.
        """
        await self._sink(event)
        for subscriber in list(self._subscribers):
            try:
                await subscriber(event)
            except Exception:
                self.unsubscribe(subscriber)

    def subscribe(self, sink: EventSink) -> Callable[[], None]:
        self._subscribers.append(sink)

        def remove() -> None:
            self.unsubscribe(sink)

        return remove

    def unsubscribe(self, sink: EventSink) -> None:
        if sink in self._subscribers:
            self._subscribers.remove(sink)

    @property
    def subscribers(self) -> int:
        return len(self._subscribers)

    @property
    def speaking(self) -> bool:
        return self.current is not None

    def state(self) -> dict[str, Any]:
        return {
            "stageId": self.id,
            "speaking": self.speaking,
            "current": self.current.as_dict() if self.current else None,
            "queue": [u.as_dict() for u in self.queue],
            "queueDepth": len(self.queue),
            "recent": [u.as_dict() for u in self.history[-10:]],
            "subscribers": self.subscribers,
        }

    def enqueue(self, utterance: Utterance) -> Utterance:
        if utterance.priority == "interrupt":
            if self.current is not None:
                self._finish(self.current, "canceled", "被新的发言打断")
            self.queue.insert(0, utterance)
        else:
            self.queue.append(utterance)
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())
        return utterance

    async def cancel(self, utterance_id: str) -> bool:
        if self.current and self.current.id == utterance_id:
            self._finish(self.current, "canceled", "调用方取消")
            self._done.set()
            return True
        for utterance in list(self.queue):
            if utterance.id == utterance_id:
                self.queue.remove(utterance)
                utterance.status = "canceled"
                utterance.ended_at = time.time()
                await self.emit(utterance.event("utterance.canceled", stageId=self.id))
                self._settle(utterance)
                return True
        return False

    async def interrupt(self) -> bool:
        if self.current is None:
            return False
        self._finish(self.current, "canceled", "被打断")
        self._done.set()
        return True

    async def clear(self) -> int:
        count = len(self.queue)
        for utterance in self.queue:
            utterance.status = "canceled"
            utterance.ended_at = time.time()
            await self.emit(utterance.event("utterance.canceled", stageId=self.id))
            self._settle(utterance)
        self.queue.clear()
        if self.current:
            await self.interrupt()
        return count

    def wait(self, utterance_id: str) -> asyncio.Future:
        future = self._waiters.get(utterance_id)
        if future is None:
            future = asyncio.get_running_loop().create_future()
            self._waiters[utterance_id] = future
        return future

    def _settle(self, utterance: Utterance) -> None:
        future = self._waiters.pop(utterance.id, None)
        if future and not future.done():
            future.set_result(utterance.as_dict())

    def _finish(self, utterance: Utterance, status: str, error: str | None = None) -> None:
        utterance.status = status
        utterance.ended_at = time.time()
        utterance.error = error
        if self.current is utterance:
            self.current = None
        self.history.append(utterance)
        self._settle(utterance)

    async def _run(self) -> None:
        while self.queue:
            utterance = self.queue.pop(0)
            if utterance.status == "canceled":
                continue
            self.current = utterance
            utterance.status = "speaking"
            utterance.started_at = time.time()
            self._done.clear()
            # Hand the browser the next clip's URL so it can warm the HTTP cache
            # while this one plays; without it every sentence starts with a
            # second of silence while the mp3 downloads.
            upcoming = next((u for u in self.queue if u.status != "canceled"), None)
            await self.emit(
                utterance.event(
                    "utterance.started",
                    stageId=self.id,
                    next={"audioUrl": upcoming.audio_url, "text": upcoming.text} if upcoming else None,
                )
            )

            duration = utterance.duration or max(1.2, min(30.0, len(utterance.text) * 0.19))
            try:
                await asyncio.wait_for(self._done.wait(), timeout=duration + 2.0)
            except asyncio.TimeoutError:
                pass
            if utterance.status == "speaking":
                self._finish(utterance, "ended")
                await self.emit(utterance.event("utterance.ended", stageId=self.id))
        self._task = None

    def played(self, utterance_id: str | None = None) -> None:
        """The browser reports the clip it was given has finished."""
        if self.current is None:
            return
        if utterance_id and self.current.id != utterance_id:
            return
        if self.current.status == "speaking":
            utterance = self.current
            self._finish(utterance, "ended")
            asyncio.create_task(self.emit(utterance.event("utterance.ended", stageId=self.id)))
        self._done.set()


def make_utterance(
    text: str,
    *,
    audio_url: str | None = None,
    duration: float = 0.0,
    expression: str | None = None,
    actions: list[str] | None = None,
    cues: list[dict[str, Any]] | None = None,
    priority: str = "queue",
    source: str = "api",
) -> Utterance:
    return Utterance(
        id="u_" + uuid.uuid4().hex[:10],
        text=text,
        audio_url=audio_url,
        duration=duration,
        expression=expression,
        actions=actions or [],
        cues=cues or [],
        priority=priority,
        source=source,
    )
