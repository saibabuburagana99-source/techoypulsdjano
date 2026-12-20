"""Chaotic FastAPI + asyncio + background-worker Target Workload Simulator.

Designed for TachyonPulse live profiling with ZERO modifications to profiler code:
  - Background OS worker thread so ``--all-threads`` captures mixed thread + async activity.
  - ``/health``: Fast normally; can be toggled to hang for post-mortem dump testing.
  - ``/api/blocking-sleep``: Hidden 50ms blocking ``time.sleep(0.05)`` inside ``async def``.
  - ``/api/blocking-json``: Rogue synchronous ``json.loads()`` inside nested coroutines.
  - ``/api/cpu-spike``: CPU-intensive prime/hash spike.
  - ``/api/memory-leak``: Deliberate bounded/resettable memory growth simulator.
  - ``/api/fast``: Lightweight endpoint used for the <2% Overhead Audit benchmark.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import os
import threading
import time
from typing import Any

from fastapi import FastAPI, Query

_STATE: dict[str, Any] = {
    "hang_health": False,
    "hang_seconds": 4.0,
    "leaked_chunks": [],
    "worker_ticks": 0,
    "stop_worker": False,
}

# Pre-build a large JSON payload so /api/blocking-json triggers a genuine sync parse spike
_LARGE_JSON_PAYLOAD = json.dumps(
    {
        "orders": [
            {
                "id": i,
                "customer": f"cust_{i}",
                "items": [{"sku": f"SKU-{j}", "qty": j + 1, "price": 19.99 * (j + 1)} for j in range(6)],
                "meta": "x" * 64,
            }
            for i in range(1800)
        ]
    }
)


def _background_worker_loop() -> None:
    """Background OS thread doing periodic work for mixed-thread profiling."""
    while not _STATE["stop_worker"]:
        # Light hash work so WorkerThread is visible under --all-threads
        digest = hashlib.sha256(f"tick-{_STATE['worker_ticks']}".encode()).hexdigest()
        if digest:
            _STATE["worker_ticks"] += 1
        time.sleep(0.05)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _STATE["stop_worker"] = False
    t = threading.Thread(target=_background_worker_loop, name="Worker-MetricsLoop", daemon=True)
    t.start()
    try:
        yield
    finally:
        _STATE["stop_worker"] = True


app = FastAPI(title="TachyonPulse Target Workload Simulator", lifespan=lifespan)


@app.get("/health")
async def health():
    if _STATE["hang_health"]:
        # Deliberately block health check to trigger Hung-Process Watchdog
        time.sleep(float(_STATE["hang_seconds"]))
    return {
        "status": "ok",
        "pid": os.getpid(),
        "worker_ticks": _STATE["worker_ticks"],
        "leaked_mb": round(len(_STATE["leaked_chunks"]) * 0.5, 2),
        "hang_health": _STATE["hang_health"],
    }


@app.get("/api/fast")
async def api_fast():
    """Ultra-lightweight async endpoint for Overhead Audit benchmarking (<2% target)."""
    return {"ok": True, "pid": os.getpid()}


def _hidden_blocking_sleep(seconds: float) -> None:
    time.sleep(seconds)


@app.get("/api/blocking-sleep")
async def api_blocking_sleep(ms: float = Query(50.0, ge=5.0, le=2000.0)):
    """Mid-project detection target: hidden 50ms blocking time.sleep() inside async def."""
    _hidden_blocking_sleep(ms / 1000.0)
    return {"endpoint": "blocking-sleep", "blocked_ms": ms, "pid": os.getpid()}


def _sync_decode_blob(raw: str) -> int:
    parsed = json.loads(raw)
    return len(parsed.get("orders", []))


async def coro_decode_blob(raw: str) -> int:
    return _sync_decode_blob(raw)


async def coro_hydrate_orders(raw: str) -> int:
    return await coro_decode_blob(raw)


@app.get("/api/blocking-json")
async def api_blocking_json(repeat: int = Query(1, ge=1, le=5)):
    """Use-case target: rogue synchronous json.loads() inside deeply nested coroutines."""
    count = 0
    for _ in range(repeat):
        count = await coro_hydrate_orders(_LARGE_JSON_PAYLOAD)
    return {"endpoint": "blocking-json", "orders_parsed": count, "repeat": repeat, "pid": os.getpid()}


def _heavy_cpu_compute(iterations: int) -> int:
    total = 0
    for i in range(iterations):
        total += (i * 1103515245 + 12345) & 0xFFFF
    return total


@app.get("/api/cpu-spike")
async def api_cpu_spike(iterations: int = Query(250_000, ge=10_000, le=3_000_000)):
    """Deliberate CPU spike inside an async route."""
    result = _heavy_cpu_compute(iterations)
    return {"endpoint": "cpu-spike", "iterations": iterations, "checksum": result}


@app.post("/api/memory-leak")
async def api_memory_leak(chunks: int = Query(4, ge=1, le=20)):
    """Append 512KB chunks (capped safely at 64MB) to simulate a memory leak."""
    if len(_STATE["leaked_chunks"]) < 128:
        for _ in range(chunks):
            _STATE["leaked_chunks"].append(bytearray(512 * 1024))
    return {"leaked_chunks": len(_STATE["leaked_chunks"]), "leaked_mb": round(len(_STATE["leaked_chunks"]) * 0.5, 2)}


@app.post("/api/memory-reset")
async def api_memory_reset():
    _STATE["leaked_chunks"].clear()
    return {"leaked_chunks": 0, "leaked_mb": 0.0}


@app.post("/api/hang-mode")
async def api_hang_mode(enabled: bool = True, seconds: float = 4.0):
    _STATE["hang_health"] = enabled
    _STATE["hang_seconds"] = max(0.5, min(seconds, 15.0))
    return {"hang_health": _STATE["hang_health"], "hang_seconds": _STATE["hang_seconds"]}


@app.get("/api/chaos")
async def api_chaos():
    """Mixed async sleep + sync JSON + CPU work in a single request."""
    await asyncio.sleep(0.005)
    _hidden_blocking_sleep(0.05)
    orders = await coro_hydrate_orders(_LARGE_JSON_PAYLOAD)
    checksum = _heavy_cpu_compute(120_000)
    return {"endpoint": "chaos", "orders": orders, "checksum": checksum}
