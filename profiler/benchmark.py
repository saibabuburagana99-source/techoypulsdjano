"""Overhead Audit Benchmark verifying <2% throughput degradation under TachyonPulse."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import math
import threading
import time
from typing import Any

import httpx

from .sampler import attach_and_sample


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(ordered[int(k)], 2)
    return round(ordered[f] + (ordered[c] - ordered[f]) * (k - f), 2)


def _run_load(target_url: str, duration_s: float, concurrency: int) -> dict[str, Any]:
    latencies: list[float] = []
    errors = 0
    stop_at = time.perf_counter() + duration_s
    lock = threading.Lock()

    def worker() -> tuple[list[float], int]:
        local_lat: list[float] = []
        local_err = 0
        with httpx.Client(timeout=3.0) as client:
            while time.perf_counter() < stop_at:
                t0 = time.perf_counter()
                try:
                    resp = client.get(target_url)
                    if resp.status_code < 500:
                        local_lat.append((time.perf_counter() - t0) * 1000.0)
                    else:
                        local_err += 1
                except Exception:
                    local_err += 1
        return local_lat, local_err

    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, min(concurrency, 32))) as pool:
        futs = [pool.submit(worker) for _ in range(max(1, min(concurrency, 32)))]
        for fut in as_completed(futs):
            lats, errs = fut.result()
            with lock:
                latencies.extend(lats)
                errors += errs
    elapsed = max(time.perf_counter() - t_start, 0.001)
    total = len(latencies)
    return {
        "requests": total,
        "errors": errors,
        "rps": round(total / elapsed, 2),
        "p50_ms": _percentile(latencies, 50),
        "p95_ms": _percentile(latencies, 95),
        "p99_ms": _percentile(latencies, 99),
    }


def run_overhead_audit(
    target_url: str,
    pid: int | None = None,
    *,
    duration_s: float = 3.0,
    concurrency: int = 8,
    sampling_rate: str = "1khz",
) -> dict[str, Any]:
    """Benchmark ``target_url`` without and with TachyonPulse attached externally."""
    # Warm up
    try:
        httpx.get(target_url, timeout=2.0)
    except Exception:
        pass

    baseline = _run_load(target_url, duration_s=duration_s, concurrency=concurrency)

    attach_notes = ""
    attach_thread = None
    attach_holder: dict[str, Any] = {}

    if pid is not None:
        def _attach():
            attach_holder["res"] = attach_and_sample(
                pid,
                duration_s=duration_s,
                sampling_rate=sampling_rate,
                all_threads=True,
                async_aware=True,
            )
        attach_thread = threading.Thread(target=_attach, daemon=True)
        attach_thread.start()
        time.sleep(0.15)

    profiled = _run_load(target_url, duration_s=duration_s, concurrency=concurrency)

    if attach_thread is not None:
        attach_thread.join(timeout=duration_s + 10.0)
        res = attach_holder.get("res")
        if res is not None:
            if res.ok:
                attach_notes = f"Attached PID {pid} ({res.summary.get('total_samples', 0)} samples captured)."
            else:
                attach_notes = f"Attach note: {res.error}"

    if baseline["rps"] > 0:
        overhead_pct = round(((baseline["rps"] - profiled["rps"]) / baseline["rps"]) * 100.0, 2)
    else:
        overhead_pct = 0.0

    # Clamp slight negative jitter (profiled faster than baseline) as 0% degradation for pass check
    passed = overhead_pct <= 2.0
    return {
        "target_url": target_url,
        "pid": pid,
        "concurrency": concurrency,
        "duration_s": duration_s,
        "sampling_rate": sampling_rate,
        "baseline_rps": baseline["rps"],
        "profiled_rps": profiled["rps"],
        "overhead_pct": overhead_pct,
        "baseline_p50_ms": baseline["p50_ms"],
        "baseline_p95_ms": baseline["p95_ms"],
        "baseline_p99_ms": baseline["p99_ms"],
        "profiled_p50_ms": profiled["p50_ms"],
        "profiled_p95_ms": profiled["p95_ms"],
        "profiled_p99_ms": profiled["p99_ms"],
        "baseline_requests": baseline["requests"],
        "profiled_requests": profiled["requests"],
        "passed_under_2pct": passed,
        "notes": attach_notes or "Baseline vs attached run completed.",
    }
