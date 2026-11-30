"""Append-only event log. Every observable thing a run does is emitted as an Event."""

from __future__ import annotations

import pathlib
import threading
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


class Event(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    seq: int = Field(ge=0)
    elapsed_s: float = Field(ge=0)
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class EventSink(Protocol):
    def emit(self, event: Event) -> None:
        """Persist or forward one event. Must not raise for well-formed events."""


class InMemorySink:
    """Collects events in a list. Intended for tests and short-lived embedding."""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def emit(self, event: Event) -> None:
        self.events.append(event)


class JsonlSink:
    """Appends one JSON object per line. Thread-safe within a process."""

    def __init__(self, path: pathlib.Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: Event) -> None:
        line = event.model_dump_json() + "\n"
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write(line)

    def read(self) -> list[Event]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as fh:
            return [Event.model_validate_json(line) for line in fh if line.strip()]
