"""Automated Hung-Process Watchdog & One-Shot Post-Mortem Snapshotter."""
from __future__ import annotations

import time
from typing import Any

import httpx

from .models import HungSnapshot, ProfileTarget
from .sampler import dump_process_stack


def check_target_health_and_dump(target: ProfileTarget, force_dump: bool = False) -> dict[str, Any]:
    """Probe ``target.health_url``; if it times out or fails, fire a one-shot Tachyon stack dump."""
    timeout_s = max(0.3, float(target.health_timeout_s))
    timeout_ms = timeout_s * 1000.0
    t0 = time.perf_counter()
    timed_out = False
    error_reason = ""
    response_ms: float | None = None

    if target.health_url and not force_dump:
        try:
            resp = httpx.get(target.health_url, timeout=timeout_s)
            response_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if resp.status_code >= 500:
                timed_out = True
                error_reason = f"Health check returned HTTP {resp.status_code}"
        except httpx.TimeoutException:
            response_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            timed_out = True
            error_reason = f"Health check timed out after {response_ms:.1f}ms (limit {timeout_ms:.0f}ms)"
        except Exception as exc:
            response_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            timed_out = True
            error_reason = f"Health check failed: {exc}"

    if not timed_out and not force_dump:
        return {
            "healthy": True,
            "dumped": False,
            "response_time_ms": response_ms,
            "timeout_ms": timeout_ms,
            "snapshot_id": None,
        }

    # Trigger one-shot thread + coroutine dump
    raw_dump = ""
    parsed_threads = []
    if target.pid:
        dump_res = dump_process_stack(target.pid, all_threads=True, async_aware=True, async_mode="all")
        raw_dump = dump_res["raw_dump"]
        parsed_threads = dump_res["parsed_threads"]
    else:
        raw_dump = "No PID configured on target."

    snap = HungSnapshot.objects.create(
        target=target,
        pid=target.pid,
        trigger="manual" if force_dump else "watchdog_timeout",
        health_url=target.health_url,
        response_time_ms=response_ms,
        timeout_ms=timeout_ms,
        error_reason=error_reason or "Manual one-shot diagnostic dump requested",
        raw_dump=raw_dump,
        parsed_threads_json=parsed_threads,
    )
    return {
        "healthy": False if timed_out else True,
        "dumped": True,
        "response_time_ms": response_ms,
        "timeout_ms": timeout_ms,
        "error_reason": snap.error_reason,
        "snapshot_id": snap.id,
        "thread_count": len(parsed_threads),
    }
