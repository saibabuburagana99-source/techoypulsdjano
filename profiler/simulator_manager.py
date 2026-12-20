"""Lifecycle manager for the FastAPI Target Workload Simulator subprocess."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any

from django.conf import settings
import httpx
import psutil

_LOCK = threading.Lock()
_SIM_PROC: subprocess.Popen[str] | None = None
_BASE_DIR = Path(__file__).resolve().parent.parent


def simulator_url() -> str:
    return f"http://{settings.TACHYON_SIMULATOR_HOST}:{settings.TACHYON_SIMULATOR_PORT}"


def _find_running_simulator_pid() -> int | None:
    if _SIM_PROC is not None and _SIM_PROC.poll() is None:
        return _SIM_PROC.pid
    for proc in psutil.process_iter(["pid", "cmdline"]):
        try:
            cmd = " ".join(proc.info.get("cmdline") or [])
            if "workload_simulator.app:app" in cmd:
                return proc.info["pid"]
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def get_simulator_status() -> dict[str, Any]:
    pid = _find_running_simulator_pid()
    url = simulator_url()
    healthy = False
    health_data: dict[str, Any] = {}
    if pid is not None:
        try:
            resp = httpx.get(f"{url}/health", timeout=1.0)
            if resp.status_code == 200:
                healthy = True
                health_data = resp.json()
        except Exception:
            healthy = False
    return {
        "running": pid is not None,
        "healthy": healthy,
        "pid": pid,
        "url": url,
        "health_url": f"{url}/health",
        "health": health_data,
    }


def start_simulator() -> dict[str, Any]:
    global _SIM_PROC
    with _LOCK:
        existing_pid = _find_running_simulator_pid()
        if existing_pid is not None:
            return get_simulator_status()

        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "workload_simulator.app:app",
            "--host",
            settings.TACHYON_SIMULATOR_HOST,
            "--port",
            str(settings.TACHYON_SIMULATOR_PORT),
            "--log-level",
            "warning",
        ]
        _SIM_PROC = subprocess.Popen(
            cmd,
            cwd=str(_BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    # Wait briefly for simulator to respond on /health
    url = simulator_url()
    deadline = time.time() + 6.0
    while time.time() < deadline:
        if _SIM_PROC.poll() is not None:
            err = (_SIM_PROC.stderr.read() if _SIM_PROC.stderr else "").strip()
            return {"running": False, "healthy": False, "pid": None, "url": url, "error": err or "Simulator exited early"}
        try:
            resp = httpx.get(f"{url}/health", timeout=0.5)
            if resp.status_code == 200:
                break
        except Exception:
            time.sleep(0.15)
    return get_simulator_status()


def stop_simulator() -> dict[str, Any]:
    global _SIM_PROC
    with _LOCK:
        pid = _find_running_simulator_pid()
        if pid is not None:
            try:
                p = psutil.Process(pid)
                p.terminate()
                p.wait(timeout=3.0)
            except Exception:
                try:
                    psutil.Process(pid).kill()
                except Exception:
                    pass
        _SIM_PROC = None
    return get_simulator_status()


def trigger_simulator_anomaly(anomaly: str) -> dict[str, Any]:
    """Fire an HTTP request against a simulator anomaly endpoint to generate real stack load."""
    url = simulator_url()
    status = get_simulator_status()
    if not status["running"]:
        return {"ok": False, "error": "Simulator is not running. Start it first."}

    try:
        if anomaly == "blocking-sleep":
            r = httpx.get(f"{url}/api/blocking-sleep?ms=60", timeout=5.0)
        elif anomaly == "blocking-json":
            r = httpx.get(f"{url}/api/blocking-json?repeat=2", timeout=10.0)
        elif anomaly == "cpu-spike":
            r = httpx.get(f"{url}/api/cpu-spike?iterations=600000", timeout=10.0)
        elif anomaly == "memory-leak":
            r = httpx.post(f"{url}/api/memory-leak?chunks=4", timeout=5.0)
        elif anomaly == "memory-reset":
            r = httpx.post(f"{url}/api/memory-reset", timeout=5.0)
        elif anomaly == "hang-on":
            r = httpx.post(f"{url}/api/hang-mode?enabled=true&seconds=5.0", timeout=5.0)
        elif anomaly == "hang-off":
            r = httpx.post(f"{url}/api/hang-mode?enabled=false&seconds=4.0", timeout=5.0)
        elif anomaly == "chaos":
            r = httpx.get(f"{url}/api/chaos", timeout=10.0)
        else:
            return {"ok": False, "error": f"Unknown anomaly: {anomaly}"}
        return {"ok": r.status_code == 200, "status_code": r.status_code, "data": r.json()}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
