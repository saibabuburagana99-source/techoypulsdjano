# TachyonPulse — Zero-Overhead Production Async & Thread Profiler (Django)

Built with **Python 3.15** (`profiling.sampling` / Tachyon PEP 799 & `sys.monitoring` PEP 669), **Django 6**, **FastAPI** (target workload simulator), **native ASGI WebSockets**, and an interactive **SVG Flamegraph & Differential APM Dashboard**.

## Requirement Coverage

| Requirement | Implementation |
|---|---|
| **External Sampler Engine** (Python 3.15 `profiling.sampling` / Tachyon) | [sampler.py](profiler/sampler.py), [tachyon_cli.py](tachyon_cli.py), `manage.py tachyon_attach` |
| **Async-Aware Stack Walking** (`--async-aware` + `-a`) | [stack_parser.py](profiler/stack_parser.py) |
| **Event-Loop Blocker Detector** (`sys.monitoring`, default `> 20ms`) | [event_loop_monitor.py](profiler/event_loop_monitor.py) + `/api/blockers/run-probe/` |
| **Differential Flamegraph Compiler** (Before vs After regressions) | [diff_engine.py](profiler/diff_engine.py) (+ optional Rust PyO3 stub in [native_diff/](native_diff/)) |
| **Live APM Dashboard & WebSockets (2s updates)** | **React + `d3-flame-graph`:** [frontend/](frontend/) (Vite) <br> **Built-in Django UI:** [dashboard.html](profiler/templates/profiler/dashboard.html), [websocket_handler.py](profiler/websocket_handler.py) |
| **Target Workload Simulator** (FastAPI + asyncio + worker thread) | [workload_simulator/app.py](workload_simulator/app.py) |
| **Overhead Audit Benchmark** (`< 2%` degradation check) | [benchmark.py](profiler/benchmark.py), `manage.py tachyon_benchmark` |
| **Hung-Process Watchdog & Post-Mortem Dumps** | [watchdog.py](profiler/watchdog.py), `manage.py tachyon_dump` |
| **Exportable HTML Performance Reports** | [report_generator.py](profiler/report_generator.py) |

## Quick Start

Activate the project's Python 3.15 virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

Run migrations (already done on initial setup):

```powershell
python manage.py migrate
```

### Start Dashboard with Native WebSockets (Recommended)

```powershell
uvicorn tachyonpulse.asgi:application --host 127.0.0.1 --port 8000
```

Or with standard Django dev server (live view falls back to HTTP polling every 2s):

```powershell
python manage.py runserver 8000
```

Open **http://127.0.0.1:8000/** for the built-in Django dashboard!

### Start React + `d3-flame-graph` Frontend (Strict Spec UI)

Keep Django running on port `8000` (above), then in a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open **http://127.0.0.1:5173/** — Vite automatically proxies `/api` and `/ws` directly to Django/uvicorn on port `8000`.

## CLI Usage

```powershell
# List live Python PIDs
python tachyon_cli.py list

# Attach externally to a running Python PID with --async-aware and --all-threads
python tachyon_cli.py attach <PID> --async-aware --all-threads -d 5 -r 1khz -o out.collapsed

# One-shot thread + coroutine post-mortem dump
python tachyon_cli.py dump <PID> --async-aware --all-threads

# Diff two folded stack snapshots
python tachyon_cli.py diff baseline.collapsed current.collapsed

# Django management commands
python manage.py tachyon_attach <PID> --duration 3
python manage.py tachyon_dump <PID>
python manage.py tachyon_benchmark http://127.0.0.1:8090/api/fast --pid <PID>
```

## Optional Rust Acceleration Blueprint

The differential flamegraph compiler runs in fast pure Python out of the box (no Cargo/Rust required). An optional PyO3/maturin Rust crate blueprint is included in `native_diff/` if you install Rust later:

```powershell
cd native_diff
maturin develop --release
```

## Running Tests

```powershell
python manage.py test
```
