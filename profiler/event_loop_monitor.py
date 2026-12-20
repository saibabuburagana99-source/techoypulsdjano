"""Event-Loop Blocker Detector powered by Python's ``sys.monitoring`` (PEP 669).

Instruments ``PY_START`` / ``PY_RETURN`` / ``PY_UNWIND`` callbacks via a dedicated
``sys.monitoring`` tool ID to identify exact coroutines and synchronous functions
holding the asyncio event loop longer than a configurable threshold (default: 20ms).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, asdict
import json
import sys
import time
import traceback
from types import CodeType
from typing import Any


@dataclass
class DetectedBlocker:
    coroutine_name: str
    blocking_function: str
    duration_ms: float
    threshold_ms: float
    severity: str
    detector: str
    stack_trace: str
    filename: str = ""
    lineno: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EventLoopBlockerMonitor:
    """Monitors an asyncio event loop using ``sys.monitoring`` (PEP 669).

    Tracks wall-clock execution duration of synchronous frames executed on the
    event-loop thread and reports any call that blocks longer than ``threshold_ms``.
    """

    def __init__(self, threshold_ms: float = 20.0, tool_id: int | None = None):
        self.threshold_ms = float(threshold_ms)
        self.tool_id = tool_id if tool_id is not None else getattr(sys.monitoring, "OPTIMIZER_ID", 5)
        self._stack: list[tuple[CodeType, float]] = []
        self._events: list[DetectedBlocker] = []
        self._active = False
        self._installed_tool_id: int | None = None
        self._current_coro_name = "MainEventLoop"

    def _pick_free_tool_id(self) -> int:
        for candidate in (2, 3, 4, 1, 5):
            if sys.monitoring.get_tool(candidate) is None:
                return candidate
        return 2

    def _on_py_start(self, code: CodeType, _instruction_offset: int) -> Any:
        if not self._active:
            return sys.monitoring.DISABLE
        now = time.perf_counter()
        self._stack.append((code, now))
        return None

    def _on_py_exit(self, code: CodeType, _instruction_offset: int, _retval: Any = None) -> Any:
        if not self._active or not self._stack:
            return None
        now = time.perf_counter()
        # Pop matching frame safely
        entry_time = None
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] is code:
                _, entry_time = self._stack.pop(idx)
                break
        if entry_time is None:
            return None
        duration_ms = (now - entry_time) * 1000.0
        if duration_ms >= self.threshold_ms:
            name = code.co_qualname if hasattr(code, "co_qualname") else code.co_name
            # Ignore internal monitoring helpers and asyncio runner wait frames
            if name in ("_run_once", "select", "poll", "epoll", "wait", "EventLoopBlockerMonitor._on_py_exit"):
                return None
            if "selectors.py" in code.co_filename or "asyncio/base_events.py" in code.co_filename:
                return None
            if "asyncio\\base_events.py" in code.co_filename:
                return None
            coro_name = self._current_coro_name
            try:
                task = asyncio.current_task()
                if task is not None:
                    coro_name = f"{task.get_name()} ({task.get_coro().__qualname__})"
            except RuntimeError:
                pass
            severity = "critical" if duration_ms >= max(self.threshold_ms * 2.5, 50.0) else "warning"
            st = "".join(traceback.format_stack(limit=8))
            self._events.append(
                DetectedBlocker(
                    coroutine_name=coro_name,
                    blocking_function=f"{name} ({code.co_filename}:{code.co_firstlineno})",
                    duration_ms=round(duration_ms, 2),
                    threshold_ms=self.threshold_ms,
                    severity=severity,
                    detector="sys_monitoring",
                    stack_trace=st,
                    filename=code.co_filename,
                    lineno=code.co_firstlineno,
                )
            )
        return None

    def _on_py_resume(self, code: CodeType, _instruction_offset: int) -> Any:
        if not self._active:
            return None
        name = code.co_qualname if hasattr(code, "co_qualname") else code.co_name
        self._current_coro_name = name
        return None

    def start(self) -> None:
        if self._active:
            return
        tid = self._pick_free_tool_id()
        sys.monitoring.use_tool_id(tid, "tachyonpulse_blocker_detector")
        self._installed_tool_id = tid
        events = sys.monitoring.events
        sys.monitoring.register_callback(tid, events.PY_START, self._on_py_start)
        sys.monitoring.register_callback(tid, events.PY_RETURN, self._on_py_exit)
        sys.monitoring.register_callback(tid, events.PY_UNWIND, self._on_py_exit)
        sys.monitoring.register_callback(tid, events.PY_RESUME, self._on_py_resume)
        sys.monitoring.set_events(tid, events.PY_START | events.PY_RETURN | events.PY_UNWIND | events.PY_RESUME)
        self._active = True

    def stop(self) -> list[DetectedBlocker]:
        if not self._active:
            return list(self._events)
        self._active = False
        tid = self._installed_tool_id
        if tid is not None:
            try:
                sys.monitoring.set_events(tid, 0)
                sys.monitoring.register_callback(tid, sys.monitoring.events.PY_START, None)
                sys.monitoring.register_callback(tid, sys.monitoring.events.PY_RETURN, None)
                sys.monitoring.register_callback(tid, sys.monitoring.events.PY_UNWIND, None)
                sys.monitoring.register_callback(tid, sys.monitoring.events.PY_RESUME, None)
                sys.monitoring.free_tool_id(tid)
            except Exception:
                pass
            self._installed_tool_id = None
        self._stack.clear()
        return list(self._events)

    @property
    def events(self) -> list[DetectedBlocker]:
        return list(self._events)


def run_live_blocker_probe(threshold_ms: float = 20.0, probe_type: str = "all") -> dict[str, Any]:
    """Run a live ``sys.monitoring`` probe against deliberate blocking coroutines.

    Proves real PEP 669 event-loop blocker detection for:
      - ``sleep``: hidden 50ms blocking ``time.sleep(0.05)`` inside ``async def``
      - ``json``: rogue synchronous ``json.loads()`` on a large nested payload
      - ``cpu``: blocking synchronous prime/hash loop inside ``async def``
    """

    def sync_blocking_sleep():
        time.sleep(0.052)

    def sync_blocking_json_loads(raw_blob: str):
        return json.loads(raw_blob)

    def sync_cpu_spin():
        acc = 0
        for i in range(600_000):
            acc += (i * 31) ^ (i >> 3)
        return acc

    async def coro_billing_sleep():
        sync_blocking_sleep()

    async def coro_hydrate_json_payload():
        payload = json.dumps({"orders": [{"id": i, "meta": "x" * 60, "tags": ["a", "b", "c"]} for i in range(2500)]})
        sync_blocking_json_loads(payload)

    async def coro_rank_cpu_spike():
        sync_cpu_spin()

    async def _run():
        monitor = EventLoopBlockerMonitor(threshold_ms=threshold_ms)
        monitor.start()
        try:
            if probe_type in ("all", "sleep"):
                await asyncio.create_task(coro_billing_sleep(), name="Task-BillingSleep")
            if probe_type in ("all", "json"):
                await asyncio.create_task(coro_hydrate_json_payload(), name="Task-JsonHydrate")
            if probe_type in ("all", "cpu"):
                await asyncio.create_task(coro_rank_cpu_spike(), name="Task-CpuRank")
        finally:
            detected = monitor.stop()
        return detected

    t0 = time.perf_counter()
    detected = asyncio.run(_run())
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    # Deduplicate keeping the most specific non-wrapper frame per coroutine
    dedup: dict[tuple[str, str], DetectedBlocker] = {}
    for ev in detected:
        if "run_live_blocker_probe.<locals>." in ev.blocking_function and "coro_" not in ev.blocking_function:
            key = (ev.coroutine_name, ev.blocking_function)
            if key not in dedup or ev.duration_ms > dedup[key].duration_ms:
                dedup[key] = ev
        elif ev.duration_ms >= threshold_ms:
            key = (ev.coroutine_name, ev.blocking_function)
            if key not in dedup or ev.duration_ms > dedup[key].duration_ms:
                dedup[key] = ev

    results = sorted(dedup.values(), key=lambda e: e.duration_ms, reverse=True)
    return {
        "threshold_ms": threshold_ms,
        "probe_type": probe_type,
        "elapsed_ms": elapsed_ms,
        "python_version": sys.version.split()[0],
        "count": len(results),
        "blockers": [b.to_dict() for b in results[:12]],
    }
