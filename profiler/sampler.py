"""External Sampler Engine wrapping Python 3.15's Tachyon (profiling.sampling / PEP 799).

Attaches externally to live Python PIDs with zero code modification, capturing
OS thread stacks and ``--async-aware`` coroutine task trees into folded stacks,
binary profiles, or one-shot post-mortem dumps.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
from typing import Any

import psutil

from .stack_parser import (
    aggregate_folded_text,
    analyze_folded_stacks,
    parse_rate_hz,
    parse_thread_dump,
)


def list_python_processes() -> list[dict[str, Any]]:
    """Discover running Python processes using psutil."""
    results: list[dict[str, Any]] = []
    my_pid = psutil.Process().pid
    for proc in psutil.process_iter(["pid", "name", "cmdline", "cpu_percent", "memory_info", "num_threads", "create_time"]):
        try:
            info = proc.info
            name = (info.get("name") or "").lower()
            cmdline = info.get("cmdline") or []
            cmd_str = " ".join(cmdline)
            if "python" not in name and "uvicorn" not in cmd_str.lower() and "fastapi" not in cmd_str.lower():
                continue
            mem = info.get("memory_info")
            rss_mb = round(mem.rss / (1024 * 1024), 1) if mem else 0.0
            results.append(
                {
                    "pid": info["pid"],
                    "name": info.get("name") or "python",
                    "cmdline": cmd_str[:220] or info.get("name") or "python",
                    "cpu_percent": round(info.get("cpu_percent") or 0.0, 1),
                    "memory_mb": rss_mb,
                    "num_threads": info.get("num_threads") or 1,
                    "is_self": info["pid"] == my_pid,
                    "is_simulator": "workload_simulator" in cmd_str,
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    results.sort(key=lambda r: (not r["is_simulator"], r["is_self"], -r["memory_mb"], r["pid"]))
    return results


def python_profiling_available() -> dict[str, Any]:
    """Report Python version and whether ``profiling.sampling`` (Tachyon) is available."""
    available = False
    try:
        import profiling.sampling  # noqa: F401
        available = True
    except ImportError:
        available = False
    return {
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "tachyon_available": available,
        "sys_monitoring_available": hasattr(sys, "monitoring"),
    }


@dataclass
class AttachResult:
    ok: bool
    pid: int
    command_line: str
    folded_stacks: str = ""
    binary_file_path: str = ""
    summary: dict[str, Any] = field(default_factory=dict)
    source: str = "tachyon"
    error: str = ""
    elapsed_s: float = 0.0


def _resolve_target_pid(pid: int) -> int:
    """On Windows, venv python.exe acts as a thin launcher; follow child python.exe if present."""
    try:
        proc = psutil.Process(pid)
        children = [c for c in proc.children(recursive=True) if "python" in (c.name() or "").lower()]
        if children:
            return children[-1].pid
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    return pid


def attach_and_sample(
    pid: int,
    *,
    duration_s: float = 3.0,
    sampling_rate: str = "1khz",
    all_threads: bool = True,
    async_aware: bool = True,
    mode: str = "wall",
    async_mode: str = "running",
    native: bool = False,
    opcodes: bool = False,
    save_binary_dir: Path | None = None,
    blocker_threshold_ms: float = 20.0,
) -> AttachResult:
    """Attach Python 3.15 ``profiling.sampling`` to a live PID and collect folded stacks."""
    if not psutil.pid_exists(pid):
        return AttachResult(
            ok=False,
            pid=pid,
            command_line="",
            error=f"Process PID {pid} does not exist or has exited.",
        )
    pid = _resolve_target_pid(pid)

    tmp_dir = Path(tempfile.mkdtemp(prefix="tachyonpulse_"))
    collapsed_path = tmp_dir / f"profile_{pid}.collapsed"
    binary_path_str = ""

    cmd = [
        sys.executable,
        "-m",
        "profiling.sampling",
        "attach",
        "-r",
        str(sampling_rate),
        "-d",
        str(max(1, min(int(round(float(duration_s))), 60))),
        "--collapsed",
        "-o",
        str(collapsed_path),
    ]
    if native:
        cmd.append("--native")
    if opcodes:
        cmd.append("--opcodes")
    if async_aware:
        cmd.append("--async-aware")
        if async_mode in ("running", "all"):
            cmd.extend(["--async-mode", async_mode])
    else:
        if all_threads:
            cmd.append("-a")
        if mode in ("wall", "cpu", "gil", "exception"):
            cmd.extend(["--mode", mode])

    cmd.append(str(pid))

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=max(15.0, float(duration_s) + 20.0),
        )
    except subprocess.TimeoutExpired:
        return AttachResult(
            ok=False,
            pid=pid,
            command_line=" ".join(cmd),
            error="Tachyon sampler timed out waiting for target process.",
            elapsed_s=round(time.perf_counter() - t0, 3),
        )
    except Exception as exc:
        return AttachResult(
            ok=False,
            pid=pid,
            command_line=" ".join(cmd),
            error=f"Failed to invoke profiling.sampling: {exc}",
            elapsed_s=round(time.perf_counter() - t0, 3),
        )

    elapsed = round(time.perf_counter() - t0, 3)

    raw_folded = ""
    if collapsed_path.exists():
        raw_folded = collapsed_path.read_text(encoding="utf-8", errors="replace")
    elif proc.stdout.strip():
        raw_folded = proc.stdout

    if proc.returncode != 0 and not raw_folded.strip():
        err = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip()
        return AttachResult(
            ok=False,
            pid=pid,
            command_line=" ".join(cmd),
            error=err,
            elapsed_s=elapsed,
        )

    folded = aggregate_folded_text(raw_folded)

    # Optionally persist the raw collapsed file inside TACHYON_DATA_DIR
    if save_binary_dir is not None and folded:
        save_binary_dir.mkdir(parents=True, exist_ok=True)
        dest = save_binary_dir / f"pid_{pid}_{int(time.time() * 1000)}.collapsed"
        dest.write_text(folded, encoding="utf-8")
        binary_path_str = str(dest)

    rate_hz = parse_rate_hz(sampling_rate)
    summary = analyze_folded_stacks(folded, threshold_ms=blocker_threshold_ms, sampling_rate_hz=rate_hz)
    summary["elapsed_s"] = elapsed
    summary["stderr_tail"] = (proc.stderr or "").strip()[-400:]

    return AttachResult(
        ok=True,
        pid=pid,
        command_line=" ".join(cmd),
        folded_stacks=folded,
        binary_file_path=binary_path_str,
        summary=summary,
        source="tachyon",
        elapsed_s=elapsed,
    )


def dump_process_stack(
    pid: int,
    *,
    all_threads: bool = True,
    async_aware: bool = True,
    async_mode: str = "all",
    native: bool = False,
) -> dict[str, Any]:
    """Perform a one-shot non-intrusive stack dump using Python 3.15 ``profiling.sampling dump``."""
    pid = _resolve_target_pid(pid)
    cmd = [sys.executable, "-m", "profiling.sampling", "dump"]
    if native:
        cmd.append("--native")
    if async_aware:
        cmd.append("--async-aware")
        if async_mode in ("running", "all"):
            cmd.extend(["--async-mode", async_mode])
    elif all_threads:
        cmd.append("-a")
    cmd.append(str(pid))

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15.0)
        raw_output = (proc.stdout or "").strip()
        err_output = (proc.stderr or "").strip()
        if proc.returncode != 0 and not raw_output:
            return {
                "ok": False,
                "command_line": " ".join(cmd),
                "raw_dump": err_output or f"dump exited with code {proc.returncode}",
                "parsed_threads": parse_thread_dump(err_output),
                "error": err_output,
            }
        combined = raw_output if raw_output else err_output
        return {
            "ok": True,
            "command_line": " ".join(cmd),
            "raw_dump": combined,
            "parsed_threads": parse_thread_dump(combined),
            "error": "",
        }
    except Exception as exc:
        msg = f"Failed to dump PID {pid}: {exc}"
        return {
            "ok": False,
            "command_line": " ".join(cmd),
            "raw_dump": msg,
            "parsed_threads": parse_thread_dump(msg),
            "error": msg,
        }


def generate_demo_folded_stacks(variant: str = "current", seed: int | None = None) -> str:
    """Generate realistic async + multi-thread folded stack traces matching the TachyonPulse spec.

    ``variant="baseline"`` simulates Commit A (healthy p99).
    ``variant="current"`` simulates Commit B (regression with rogue sync ``json.loads()``
    and hidden 50ms ``time.sleep()`` inside nested ``async def`` coroutines).
    """
    rng = random.Random(seed)
    jitter = lambda base, spread=0.08: max(1, int(base * (1.0 + rng.uniform(-spread, spread))))

    lines = [
        f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;starlette.middleware.BaseHTTPMiddleware.__call__;fastapi.routing.app;Task-OrderAPI;route_get_orders;service.fetch_orders;repo.query_async_pool;asyncpg.connection.fetch {jitter(420)}",
        f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;starlette.middleware.BaseHTTPMiddleware.__call__;fastapi.routing.app;Task-OrderAPI;route_get_orders;service.serialize_response;pydantic.BaseModel.model_dump {jitter(210)}",
        f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;starlette.middleware.BaseHTTPMiddleware.__call__;fastapi.routing.app;Task-HealthCheck;route_health_check {jitter(95)}",
        f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;starlette.middleware.BaseHTTPMiddleware.__call__;fastapi.routing.app;Task-AuthMiddleware;verify_jwt_token;hashlib.pbkdf2_hmac {jitter(140 if variant == 'baseline' else 260)}",
        f"[thread:Worker-1];threading.Thread._bootstrap_inner;worker.background_loop;worker.flush_metrics_batch;gzip.compress {jitter(190)}",
        f"[thread:Worker-1];threading.Thread._bootstrap_inner;worker.background_loop;worker.recompute_cache;collections.Counter.most_common {jitter(115)}",
        f"[thread:Worker-2];threading.Thread._bootstrap_inner;telemetry.export_loop;telemetry.encode_spans;<native> {jitter(130)}",
    ]

    if variant == "baseline":
        lines.extend([
            f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;fastapi.routing.app;Task-AnalyticsAPI;route_analytics;service.parse_cached_payload;json.loads {jitter(65)}",
            f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;fastapi.routing.app;Task-Recommendation;route_recommend;service.score_candidates;math.fsum {jitter(110)}",
            f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;fastapi.routing.app;Task-BillingSync;route_billing_sync;asyncio.sleep {jitter(80)}",
        ])
    else:
        # Commit B: Severe regression! Rogue synchronous json.loads() + hidden 50ms time.sleep() + GC pressure
        lines.extend([
            f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;fastapi.routing.app;Task-AnalyticsAPI;route_analytics;coro_hydrate_orders;coro_decode_blob;json.loads;json.decoder.raw_decode {jitter(680)}",
            f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;fastapi.routing.app;Task-BillingSync;route_billing_sync;coro_reconcile_invoice;time.sleep {jitter(390)}",
            f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;fastapi.routing.app;Task-Recommendation;route_recommend;service.score_candidates;heavy_cpu_rank_loop {jitter(310)}",
            f"[thread:MainThread];uvicorn.server.main_loop;asyncio.runners.run;asyncio.base_events._run_once;fastapi.routing.app;Task-MemoryLeak;route_leak_probe;append_unbounded_cache;<GC> {jitter(120)}",
        ])

    return aggregate_folded_text("\n".join(lines))
