"""Django views and JSON REST API for TachyonPulse APM & Async/Thread Profiler."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .benchmark import run_overhead_audit
from .diff_engine import compute_differential_flamegraph
from .event_loop_monitor import run_live_blocker_probe
from .models import (
    BlockerEvent,
    DiffReport,
    HungSnapshot,
    OverheadBenchmark,
    ProfileSnapshot,
    ProfileTarget,
)
from .report_generator import render_diff_html_report, render_snapshot_html_report
from .sampler import (
    attach_and_sample,
    dump_process_stack,
    generate_demo_folded_stacks,
    list_python_processes,
    python_profiling_available,
)
from .simulator_manager import (
    get_simulator_status,
    simulator_url,
    start_simulator,
    stop_simulator,
    trigger_simulator_anomaly,
)
from .stack_parser import (
    aggregate_folded_text,
    analyze_folded_stacks,
    build_flamegraph_tree,
    parse_rate_hz,
    parse_thread_dump,
)
from .watchdog import check_target_health_and_dump


def _json_body(request) -> dict[str, Any]:
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode("utf-8"))
    except Exception:
        return {}


def _serialize_snapshot(snap: ProfileSnapshot, include_folded: bool = False) -> dict[str, Any]:
    data = {
        "id": snap.id,
        "label": snap.label,
        "target_id": snap.target_id,
        "pid": snap.pid,
        "sampling_rate": snap.sampling_rate,
        "duration_s": snap.duration_s,
        "async_aware": snap.async_aware,
        "all_threads": snap.all_threads,
        "mode": snap.mode,
        "async_mode": snap.async_mode,
        "source": snap.source,
        "total_samples": snap.total_samples,
        "unique_stacks": snap.unique_stacks,
        "thread_count": snap.thread_count,
        "coroutine_count": snap.coroutine_count,
        "blocker_count": snap.blocker_count,
        "top_function": snap.top_function,
        "commit_tag": snap.commit_tag,
        "command_line": snap.command_line,
        "summary": snap.summary_json or {},
        "error_message": snap.error_message,
        "created_at": snap.created_at.isoformat(),
    }
    if include_folded:
        data["folded_stacks"] = snap.folded_stacks
    return data


def _serialize_target(t: ProfileTarget) -> dict[str, Any]:
    return {
        "id": t.id,
        "name": t.name,
        "pid": t.pid,
        "health_url": t.health_url,
        "health_timeout_s": t.health_timeout_s,
        "blocker_threshold_ms": t.blocker_threshold_ms,
        "watchdog_enabled": t.watchdog_enabled,
        "is_simulator": t.is_simulator,
        "notes": t.notes,
        "updated_at": t.updated_at.isoformat(),
    }


def _persist_blockers_from_summary(snapshot: ProfileSnapshot, summary: dict[str, Any], threshold_ms: float) -> None:
    for blk in summary.get("detected_blockers", []):
        BlockerEvent.objects.create(
            snapshot=snapshot,
            target=snapshot.target,
            coroutine_name=str(blk.get("coroutine_name", "MainEventLoop"))[:240],
            blocking_function=str(blk.get("blocking_function", "unknown"))[:300],
            duration_ms=float(blk.get("estimated_ms", threshold_ms)),
            threshold_ms=threshold_ms,
            severity=blk.get("severity", "warning"),
            detector="tachyon_async",
            stack_trace=str(blk.get("stack_trace", "")),
            metadata={"reason": blk.get("reason", ""), "samples": blk.get("samples", 0), "share_pct": blk.get("share_pct", 0)},
        )


def dashboard_view(request):
    """Render the TachyonPulse APM Dashboard."""
    env = python_profiling_available()
    context = {
        "python_version": env["python_version"],
        "tachyon_available": env["tachyon_available"],
        "sys_monitoring_available": env["sys_monitoring_available"],
        "default_blocker_ms": settings.TACHYON_DEFAULT_BLOCKER_MS,
        "simulator_url": simulator_url(),
    }
    return render(request, "profiler/dashboard.html", context)


def api_status(request):
    env = python_profiling_available()
    return JsonResponse(
        {
            **env,
            "counts": {
                "snapshots": ProfileSnapshot.objects.count(),
                "diffs": DiffReport.objects.count(),
                "blockers": BlockerEvent.objects.count(),
                "hung_snapshots": HungSnapshot.objects.count(),
                "benchmarks": OverheadBenchmark.objects.count(),
                "targets": ProfileTarget.objects.count(),
            },
            "simulator": get_simulator_status(),
            "defaults": {
                "blocker_threshold_ms": settings.TACHYON_DEFAULT_BLOCKER_MS,
                "live_interval_s": settings.TACHYON_LIVE_INTERVAL_S,
            },
        }
    )


def api_processes(request):
    return JsonResponse({"processes": list_python_processes()})


# ---------------- Simulator API ----------------

def api_simulator_status(request):
    return JsonResponse(get_simulator_status())


@csrf_exempt
@require_http_methods(["POST"])
def api_simulator_start(request):
    status = start_simulator()
    if status.get("running") and status.get("pid"):
        ProfileTarget.objects.update_or_create(
            is_simulator=True,
            defaults={
                "name": "FastAPI Workload Simulator",
                "pid": status["pid"],
                "health_url": status["health_url"],
                "health_timeout_s": settings.TACHYON_HEALTH_TIMEOUT_S,
                "blocker_threshold_ms": settings.TACHYON_DEFAULT_BLOCKER_MS,
                "watchdog_enabled": True,
                "notes": "Auto-registered chaotic FastAPI + asyncio target service.",
            },
        )
    return JsonResponse(status)


@csrf_exempt
@require_http_methods(["POST"])
def api_simulator_stop(request):
    return JsonResponse(stop_simulator())


@csrf_exempt
@require_http_methods(["POST"])
def api_simulator_trigger(request):
    body = _json_body(request)
    anomaly = body.get("anomaly", "blocking-json")
    return JsonResponse(trigger_simulator_anomaly(anomaly))


# ---------------- Targets API ----------------

@csrf_exempt
@require_http_methods(["GET", "POST"])
def api_targets(request):
    if request.method == "GET":
        return JsonResponse({"targets": [_serialize_target(t) for t in ProfileTarget.objects.all()]})
    body = _json_body(request)
    name = (body.get("name") or "").strip()
    if not name:
        return JsonResponse({"error": "Target name is required."}, status=400)
    target = ProfileTarget.objects.create(
        name=name,
        pid=int(body["pid"]) if body.get("pid") else None,
        health_url=(body.get("health_url") or "").strip(),
        health_timeout_s=float(body.get("health_timeout_s") or 2.0),
        blocker_threshold_ms=float(body.get("blocker_threshold_ms") or settings.TACHYON_DEFAULT_BLOCKER_MS),
        watchdog_enabled=bool(body.get("watchdog_enabled", False)),
        notes=(body.get("notes") or "").strip(),
    )
    return JsonResponse(_serialize_target(target), status=201)


@csrf_exempt
@require_http_methods(["GET", "DELETE"])
def api_target_detail(request, target_id: int):
    target = get_object_or_404(ProfileTarget, id=target_id)
    if request.method == "DELETE":
        target.delete()
        return JsonResponse({"deleted": True})
    return JsonResponse(_serialize_target(target))


# ---------------- Snapshots API ----------------

def api_snapshots(request):
    qs = ProfileSnapshot.objects.all()[:50]
    return JsonResponse({"snapshots": [_serialize_snapshot(s) for s in qs]})


@csrf_exempt
@require_http_methods(["GET", "DELETE"])
def api_snapshot_detail(request, snapshot_id: int):
    snap = get_object_or_404(ProfileSnapshot, id=snapshot_id)
    if request.method == "DELETE":
        snap.delete()
        return JsonResponse({"deleted": True})
    return JsonResponse(_serialize_snapshot(snap, include_folded=True))


def api_snapshot_flamegraph(request, snapshot_id: int):
    snap = get_object_or_404(ProfileSnapshot, id=snapshot_id)
    tree = build_flamegraph_tree(snap.folded_stacks, root_name=snap.label)
    return JsonResponse({"snapshot": _serialize_snapshot(snap), "tree": tree})


def api_snapshot_export_html(request, snapshot_id: int):
    snap = get_object_or_404(ProfileSnapshot, id=snapshot_id)
    html_content = render_snapshot_html_report(snap)
    resp = HttpResponse(html_content, content_type="text/html; charset=utf-8")
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in snap.label)[:60]
    resp["Content-Disposition"] = f'attachment; filename="tachyonpulse_{safe_name}_{snap.id}.html"'
    return resp


@csrf_exempt
@require_http_methods(["POST"])
def api_attach_profile(request):
    body = _json_body(request)
    pid_raw = body.get("pid")
    if not pid_raw:
        return JsonResponse({"error": "PID is required."}, status=400)
    try:
        pid = int(pid_raw)
    except ValueError:
        return JsonResponse({"error": "Invalid PID."}, status=400)

    duration_s = float(body.get("duration_s") or 3.0)
    sampling_rate = str(body.get("sampling_rate") or "1khz")
    all_threads = bool(body.get("all_threads", True))
    async_aware = bool(body.get("async_aware", True))
    mode = str(body.get("mode") or "wall")
    async_mode = str(body.get("async_mode") or "running")
    native = bool(body.get("native", False))
    threshold_ms = float(body.get("blocker_threshold_ms") or settings.TACHYON_DEFAULT_BLOCKER_MS)
    label = (body.get("label") or f"PID {pid} ({sampling_rate})").strip()
    commit_tag = (body.get("commit_tag") or "").strip()

    target = None
    if body.get("target_id"):
        target = ProfileTarget.objects.filter(id=body["target_id"]).first()

    res = attach_and_sample(
        pid,
        duration_s=duration_s,
        sampling_rate=sampling_rate,
        all_threads=all_threads,
        async_aware=async_aware,
        mode=mode,
        async_mode=async_mode,
        native=native,
        save_binary_dir=Path(settings.TACHYON_DATA_DIR),
        blocker_threshold_ms=threshold_ms,
    )

    if not res.ok:
        return JsonResponse({"error": res.error, "command_line": res.command_line}, status=400)

    summary = res.summary
    snap = ProfileSnapshot.objects.create(
        label=label,
        target=target,
        pid=pid,
        command_line=res.command_line,
        sampling_rate=sampling_rate,
        duration_s=duration_s,
        async_aware=async_aware,
        all_threads=all_threads,
        mode=mode,
        async_mode=async_mode,
        source="tachyon",
        total_samples=summary.get("total_samples", 0),
        unique_stacks=summary.get("unique_stacks", 0),
        thread_count=summary.get("thread_count", 0),
        coroutine_count=summary.get("coroutine_count", 0),
        blocker_count=summary.get("blocker_count", 0),
        top_function=summary.get("top_function", ""),
        folded_stacks=res.folded_stacks,
        binary_file_path=res.binary_file_path,
        summary_json=summary,
        commit_tag=commit_tag,
    )
    _persist_blockers_from_summary(snap, summary, threshold_ms)
    return JsonResponse(_serialize_snapshot(snap), status=201)


@csrf_exempt
@require_http_methods(["POST"])
def api_upload_snapshot(request):
    body = _json_body(request)
    folded = aggregate_folded_text(body.get("folded_stacks") or "")
    if not folded:
        return JsonResponse({"error": "No valid folded stack lines found (expected 'a;b;c 42')."}, status=400)
    label = (body.get("label") or "Uploaded Folded Profile").strip()
    sampling_rate = str(body.get("sampling_rate") or "1khz")
    threshold_ms = float(body.get("blocker_threshold_ms") or settings.TACHYON_DEFAULT_BLOCKER_MS)
    summary = analyze_folded_stacks(folded, threshold_ms=threshold_ms, sampling_rate_hz=parse_rate_hz(sampling_rate))
    snap = ProfileSnapshot.objects.create(
        label=label,
        sampling_rate=sampling_rate,
        async_aware=True,
        all_threads=True,
        source="upload",
        total_samples=summary["total_samples"],
        unique_stacks=summary["unique_stacks"],
        thread_count=summary["thread_count"],
        coroutine_count=summary["coroutine_count"],
        blocker_count=summary["blocker_count"],
        top_function=summary["top_function"],
        folded_stacks=folded,
        summary_json=summary,
        commit_tag=(body.get("commit_tag") or "").strip(),
    )
    _persist_blockers_from_summary(snap, summary, threshold_ms)
    return JsonResponse(_serialize_snapshot(snap), status=201)


@csrf_exempt
@require_http_methods(["POST"])
def api_create_demo_snapshots(request):
    """Create a Commit A (Baseline) vs Commit B (Regression) pair + DiffReport for instant exploration."""
    threshold_ms = float(settings.TACHYON_DEFAULT_BLOCKER_MS)

    base_folded = generate_demo_folded_stacks("baseline", seed=42)
    base_summary = analyze_folded_stacks(base_folded, threshold_ms=threshold_ms)
    base_snap = ProfileSnapshot.objects.create(
        label="Commit A - Baseline (Healthy p99)",
        sampling_rate="1khz",
        duration_s=5.0,
        async_aware=True,
        all_threads=True,
        source="synthetic",
        total_samples=base_summary["total_samples"],
        unique_stacks=base_summary["unique_stacks"],
        thread_count=base_summary["thread_count"],
        coroutine_count=base_summary["coroutine_count"],
        blocker_count=base_summary["blocker_count"],
        top_function=base_summary["top_function"],
        folded_stacks=base_folded,
        summary_json=base_summary,
        commit_tag="commit-a1b2c3",
    )

    curr_folded = generate_demo_folded_stacks("current", seed=99)
    curr_summary = analyze_folded_stacks(curr_folded, threshold_ms=threshold_ms)
    curr_snap = ProfileSnapshot.objects.create(
        label="Commit B - p99 Spike (json.loads + time.sleep)",
        sampling_rate="1khz",
        duration_s=5.0,
        async_aware=True,
        all_threads=True,
        source="synthetic",
        total_samples=curr_summary["total_samples"],
        unique_stacks=curr_summary["unique_stacks"],
        thread_count=curr_summary["thread_count"],
        coroutine_count=curr_summary["coroutine_count"],
        blocker_count=curr_summary["blocker_count"],
        top_function=curr_summary["top_function"],
        folded_stacks=curr_folded,
        summary_json=curr_summary,
        commit_tag="commit-d4e5f6",
    )
    _persist_blockers_from_summary(curr_snap, curr_summary, threshold_ms)

    diff_data = compute_differential_flamegraph(base_folded, curr_folded, root_name="Commit A vs Commit B")
    diff_report = DiffReport.objects.create(
        label="Commit A vs Commit B (p99 Regression)",
        baseline=base_snap,
        current=curr_snap,
        baseline_samples=diff_data["baseline_samples"],
        current_samples=diff_data["current_samples"],
        delta_samples=diff_data["delta_samples"],
        delta_pct=diff_data["delta_pct"],
        top_regression_func=diff_data["top_regression_func"],
        top_regression_delta=diff_data["top_regression_delta"],
        regressions_json=diff_data["regressions"],
        diff_tree_json=diff_data["diff_tree"],
    )

    return JsonResponse(
        {
            "baseline": _serialize_snapshot(base_snap),
            "current": _serialize_snapshot(curr_snap),
            "diff_id": diff_report.id,
        },
        status=201,
    )


# ---------------- Differential Flamegraph API ----------------

@csrf_exempt
@require_http_methods(["GET", "POST"])
def api_diffs(request):
    if request.method == "GET":
        diffs = DiffReport.objects.select_related("baseline", "current").all()[:30]
        return JsonResponse(
            {
                "diffs": [
                    {
                        "id": d.id,
                        "label": d.label,
                        "baseline_id": d.baseline_id,
                        "baseline_label": d.baseline.label,
                        "current_id": d.current_id,
                        "current_label": d.current.label,
                        "baseline_samples": d.baseline_samples,
                        "current_samples": d.current_samples,
                        "delta_samples": d.delta_samples,
                        "delta_pct": d.delta_pct,
                        "top_regression_func": d.top_regression_func,
                        "top_regression_delta": d.top_regression_delta,
                        "created_at": d.created_at.isoformat(),
                    }
                    for d in diffs
                ]
            }
        )

    body = _json_body(request)
    base_id = body.get("baseline_id")
    curr_id = body.get("current_id")
    if not base_id or not curr_id:
        return JsonResponse({"error": "baseline_id and current_id are required."}, status=400)
    baseline = get_object_or_404(ProfileSnapshot, id=int(base_id))
    current = get_object_or_404(ProfileSnapshot, id=int(curr_id))
    label = (body.get("label") or f"{baseline.label} vs {current.label}").strip()

    diff_data = compute_differential_flamegraph(
        baseline.folded_stacks,
        current.folded_stacks,
        root_name=f"diff: {label}",
    )
    report = DiffReport.objects.create(
        label=label,
        baseline=baseline,
        current=current,
        baseline_samples=diff_data["baseline_samples"],
        current_samples=diff_data["current_samples"],
        delta_samples=diff_data["delta_samples"],
        delta_pct=diff_data["delta_pct"],
        top_regression_func=diff_data["top_regression_func"],
        top_regression_delta=diff_data["top_regression_delta"],
        regressions_json=diff_data["regressions"],
        diff_tree_json=diff_data["diff_tree"],
    )
    return JsonResponse(
        {
            "id": report.id,
            "label": report.label,
            "baseline_samples": report.baseline_samples,
            "current_samples": report.current_samples,
            "delta_samples": report.delta_samples,
            "delta_pct": report.delta_pct,
            "top_regression_func": report.top_regression_func,
            "top_regression_delta": report.top_regression_delta,
            "regressions": report.regressions_json,
            "diff_tree": report.diff_tree_json,
        },
        status=201,
    )


@csrf_exempt
@require_http_methods(["GET", "DELETE"])
def api_diff_detail(request, diff_id: int):
    d = get_object_or_404(DiffReport.objects.select_related("baseline", "current"), id=diff_id)
    if request.method == "DELETE":
        d.delete()
        return JsonResponse({"deleted": True})
    return JsonResponse(
        {
            "id": d.id,
            "label": d.label,
            "baseline_id": d.baseline_id,
            "baseline_label": d.baseline.label,
            "current_id": d.current_id,
            "current_label": d.current.label,
            "baseline_samples": d.baseline_samples,
            "current_samples": d.current_samples,
            "delta_samples": d.delta_samples,
            "delta_pct": d.delta_pct,
            "top_regression_func": d.top_regression_func,
            "top_regression_delta": d.top_regression_delta,
            "regressions": d.regressions_json,
            "diff_tree": d.diff_tree_json,
            "created_at": d.created_at.isoformat(),
        }
    )


def api_diff_export_html(request, diff_id: int):
    d = get_object_or_404(DiffReport.objects.select_related("baseline", "current"), id=diff_id)
    html_content = render_diff_html_report(d)
    resp = HttpResponse(html_content, content_type="text/html; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="tachyonpulse_diff_{d.id}.html"'
    return resp


# ---------------- Event-Loop Blockers API ----------------

def api_blockers(request):
    qs = BlockerEvent.objects.all()[:100]
    return JsonResponse(
        {
            "blockers": [
                {
                    "id": b.id,
                    "snapshot_id": b.snapshot_id,
                    "coroutine_name": b.coroutine_name,
                    "blocking_function": b.blocking_function,
                    "duration_ms": b.duration_ms,
                    "threshold_ms": b.threshold_ms,
                    "severity": b.severity,
                    "detector": b.detector,
                    "stack_trace": b.stack_trace,
                    "metadata": b.metadata,
                    "created_at": b.created_at.isoformat(),
                }
                for b in qs
            ]
        }
    )


@csrf_exempt
@require_http_methods(["POST"])
def api_run_blocker_probe(request):
    body = _json_body(request)
    threshold_ms = float(body.get("threshold_ms") or settings.TACHYON_DEFAULT_BLOCKER_MS)
    probe_type = str(body.get("probe_type") or "all")
    result = run_live_blocker_probe(threshold_ms=threshold_ms, probe_type=probe_type)
    saved = []
    for blk in result["blockers"]:
        ev = BlockerEvent.objects.create(
            coroutine_name=blk["coroutine_name"][:240],
            blocking_function=blk["blocking_function"][:300],
            duration_ms=blk["duration_ms"],
            threshold_ms=threshold_ms,
            severity=blk["severity"],
            detector="sys_monitoring",
            stack_trace=blk["stack_trace"],
            metadata={"filename": blk["filename"], "lineno": blk["lineno"], "probe_type": probe_type},
        )
        saved.append(ev.id)
    result["saved_ids"] = saved
    return JsonResponse(result)


# ---------------- Hung-Process Snapshots API ----------------

def api_hung_snapshots(request):
    qs = HungSnapshot.objects.all()[:40]
    return JsonResponse(
        {
            "hung_snapshots": [
                {
                    "id": h.id,
                    "target_id": h.target_id,
                    "pid": h.pid,
                    "trigger": h.trigger,
                    "health_url": h.health_url,
                    "response_time_ms": h.response_time_ms,
                    "timeout_ms": h.timeout_ms,
                    "error_reason": h.error_reason,
                    "raw_dump": h.raw_dump,
                    "parsed_threads": h.parsed_threads_json,
                    "created_at": h.created_at.isoformat(),
                }
                for h in qs
            ]
        }
    )


@csrf_exempt
@require_http_methods(["POST"])
def api_trigger_hung_dump(request):
    body = _json_body(request)
    pid_raw = body.get("pid")
    if not pid_raw:
        return JsonResponse({"error": "PID is required."}, status=400)
    pid = int(pid_raw)
    res = dump_process_stack(pid, all_threads=True, async_aware=True, async_mode="all")
    snap = HungSnapshot.objects.create(
        pid=pid,
        trigger="manual",
        error_reason="Manual one-shot dump triggered from TachyonPulse Dashboard",
        raw_dump=res["raw_dump"],
        parsed_threads_json=res["parsed_threads"] or parse_thread_dump(res["raw_dump"]),
    )
    return JsonResponse(
        {
            "id": snap.id,
            "pid": snap.pid,
            "ok": res["ok"],
            "raw_dump": snap.raw_dump,
            "parsed_threads": snap.parsed_threads_json,
        },
        status=201,
    )


@csrf_exempt
@require_http_methods(["POST"])
def api_check_health_watchdog(request):
    body = _json_body(request)
    target_id = body.get("target_id")
    if target_id:
        target = get_object_or_404(ProfileTarget, id=int(target_id))
    else:
        sim = get_simulator_status()
        if not sim["running"]:
            return JsonResponse({"error": "No target_id provided and simulator is not running."}, status=400)
        target, _ = ProfileTarget.objects.update_or_create(
            is_simulator=True,
            defaults={
                "name": "FastAPI Workload Simulator",
                "pid": sim["pid"],
                "health_url": sim["health_url"],
                "health_timeout_s": float(body.get("timeout_s") or 1.2),
                "watchdog_enabled": True,
            },
        )
    if body.get("timeout_s"):
        target.health_timeout_s = float(body["timeout_s"])
    result = check_target_health_and_dump(target, force_dump=bool(body.get("force_dump", False)))
    return JsonResponse(result)


# ---------------- Overhead Audit Benchmarks API ----------------

def api_benchmarks(request):
    qs = OverheadBenchmark.objects.all()[:25]
    return JsonResponse(
        {
            "benchmarks": [
                {
                    "id": b.id,
                    "target_url": b.target_url,
                    "pid": b.pid,
                    "concurrency": b.concurrency,
                    "duration_s": b.duration_s,
                    "baseline_rps": b.baseline_rps,
                    "profiled_rps": b.profiled_rps,
                    "overhead_pct": b.overhead_pct,
                    "baseline_p50_ms": b.baseline_p50_ms,
                    "baseline_p95_ms": b.baseline_p95_ms,
                    "baseline_p99_ms": b.baseline_p99_ms,
                    "profiled_p50_ms": b.profiled_p50_ms,
                    "profiled_p95_ms": b.profiled_p95_ms,
                    "profiled_p99_ms": b.profiled_p99_ms,
                    "baseline_requests": b.baseline_requests,
                    "profiled_requests": b.profiled_requests,
                    "passed_under_2pct": b.passed_under_2pct,
                    "sampling_rate": b.sampling_rate,
                    "notes": b.notes,
                    "created_at": b.created_at.isoformat(),
                }
                for b in qs
            ]
        }
    )


@csrf_exempt
@require_http_methods(["POST"])
def api_run_benchmark(request):
    body = _json_body(request)
    sim = get_simulator_status()
    target_url = (body.get("target_url") or f"{simulator_url()}/api/fast").strip()
    pid = int(body["pid"]) if body.get("pid") else (sim["pid"] if sim["running"] else None)
    duration_s = max(1.0, min(float(body.get("duration_s") or 2.5), 15.0))
    concurrency = max(1, min(int(body.get("concurrency") or 8), 32))
    sampling_rate = str(body.get("sampling_rate") or "1khz")

    result = run_overhead_audit(
        target_url,
        pid=pid,
        duration_s=duration_s,
        concurrency=concurrency,
        sampling_rate=sampling_rate,
    )
    b = OverheadBenchmark.objects.create(**result)
    return JsonResponse({"id": b.id, **result}, status=201)
