"""Structured, privacy-aware execution traces for QuantAgent.

The trace records observable runtime facts (tool calls, status, latency and
token usage).  It intentionally does not store hidden chain-of-thought.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from pydantic import BaseModel, Field


class TraceEvent(BaseModel):
    """One auditable runtime event emitted by an Agent."""

    run_id: str
    agent: str
    step: int = Field(default=0, ge=0)
    event_type: str
    tool: str | None = None
    success: bool | None = None
    latency_ms: float | None = Field(default=None, ge=0)
    token_usage: int | None = Field(default=None, ge=0)
    error_type: str | None = None
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class TraceRecorder:
    """Thread-safe in-memory recorder with JSONL export support."""

    def __init__(self, run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex
        self._events: list[TraceEvent] = []
        self._lock = threading.Lock()

    def emit(
        self,
        *,
        agent: str,
        event_type: str,
        step: int = 0,
        tool: str | None = None,
        success: bool | None = None,
        latency_ms: float | None = None,
        token_usage: int | None = None,
        error_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> TraceEvent:
        event = TraceEvent(
            run_id=self.run_id,
            agent=agent,
            step=step,
            event_type=event_type,
            tool=tool,
            success=success,
            latency_ms=latency_ms,
            token_usage=token_usage,
            error_type=error_type,
            metadata=metadata or {},
        )
        with self._lock:
            self._events.append(event)
        return event

    @property
    def events(self) -> list[TraceEvent]:
        with self._lock:
            return [event.model_copy(deep=True) for event in self._events]

    def clear(self) -> None:
        with self._lock:
            self._events.clear()

    def export_jsonl(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as handle:
            for event in self.events:
                handle.write(event.model_dump_json() + "\n")
        return target

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "TraceRecorder":
        events = load_trace_events(path)
        recorder = cls(run_id=events[0].run_id if events else None)
        with recorder._lock:
            recorder._events.extend(events)
        return recorder


class trace_timer:
    """Small context manager for consistently measuring elapsed milliseconds."""

    def __init__(self):
        self.started = 0.0
        self.latency_ms = 0.0

    def __enter__(self) -> "trace_timer":
        self.started = time.perf_counter()
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.latency_ms = (time.perf_counter() - self.started) * 1000


def load_trace_events(path: str | Path) -> list[TraceEvent]:
    """Load a JSON array or JSONL trace without executing any code."""

    source = Path(path)
    text = source.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        payload = json.loads(text)
        return [TraceEvent.model_validate(item) for item in payload]
    return [TraceEvent.model_validate_json(line) for line in text.splitlines() if line.strip()]


def merge_trace_events(groups: Iterable[Iterable[TraceEvent]]) -> list[TraceEvent]:
    """Merge multiple trace streams into stable timestamp order."""

    return sorted(
        (event for group in groups for event in group),
        key=lambda event: (event.timestamp, event.agent, event.step),
    )


def validate_tool_arguments(
    tools: Iterable[dict[str, Any]],
    tool_name: str,
    arguments: dict[str, Any],
) -> bool:
    """Validate the required fields and primitive JSON types used by a tool.

    This deliberately implements only the subset of JSON Schema present in the
    project's skill descriptors.  Runtime business validation remains the
    responsibility of each Pydantic-backed skill.
    """

    if not isinstance(arguments, dict):
        return False
    schema = next(
        (
            item.get("function", {})
            for item in tools
            if item.get("function", {}).get("name") == tool_name
        ),
        None,
    )
    if schema is None:
        return False
    parameters = schema.get("parameters", {})
    required = parameters.get("required", [])
    if any(name not in arguments for name in required):
        return False
    python_types = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "array": list,
        "object": dict,
    }
    for name, value in arguments.items():
        definition = parameters.get("properties", {}).get(name)
        if not definition:
            continue
        expected = python_types.get(definition.get("type"))
        if expected and not isinstance(value, expected):
            return False
        if "enum" in definition and value not in definition["enum"]:
            return False
    return True
