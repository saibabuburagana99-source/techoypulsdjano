"""URL routes for TachyonPulse dashboard and REST API."""
from django.urls import path
from . import views

urlpatterns = [
    # Main APM Dashboard UI
    path("", views.dashboard_view, name="dashboard"),

    # System & Live Python PID discovery
    path("api/status/", views.api_status, name="api_status"),
    path("api/processes/", views.api_processes, name="api_processes"),

    # Target Workload Simulator control
    path("api/simulator/status/", views.api_simulator_status, name="api_simulator_status"),
    path("api/simulator/start/", views.api_simulator_start, name="api_simulator_start"),
    path("api/simulator/stop/", views.api_simulator_stop, name="api_simulator_stop"),
    path("api/simulator/trigger/", views.api_simulator_trigger, name="api_simulator_trigger"),

    # Targets CRUD
    path("api/targets/", views.api_targets, name="api_targets"),
    path("api/targets/<int:target_id>/", views.api_target_detail, name="api_target_detail"),

    # Profiling Snapshots (Tachyon attach, upload, demo, flamegraph, report)
    path("api/snapshots/", views.api_snapshots, name="api_snapshots"),
    path("api/snapshots/attach/", views.api_attach_profile, name="api_attach_profile"),
    path("api/snapshots/demo/", views.api_create_demo_snapshots, name="api_create_demo_snapshots"),
    path("api/snapshots/upload/", views.api_upload_snapshot, name="api_upload_snapshot"),
    path("api/snapshots/<int:snapshot_id>/", views.api_snapshot_detail, name="api_snapshot_detail"),
    path("api/snapshots/<int:snapshot_id>/flamegraph/", views.api_snapshot_flamegraph, name="api_snapshot_flamegraph"),
    path("api/snapshots/<int:snapshot_id>/export/", views.api_snapshot_export_html, name="api_snapshot_export_html"),

    # Differential Flamegraph Engine
    path("api/diffs/", views.api_diffs, name="api_diffs"),
    path("api/diffs/<int:diff_id>/", views.api_diff_detail, name="api_diff_detail"),
    path("api/diffs/<int:diff_id>/export/", views.api_diff_export_html, name="api_diff_export_html"),

    # Event-Loop Blocker Detector (sys.monitoring)
    path("api/blockers/", views.api_blockers, name="api_blockers"),
    path("api/blockers/run-probe/", views.api_run_blocker_probe, name="api_run_blocker_probe"),

    # Hung-Process Watchdog & One-Shot Dumps
    path("api/hung-snapshots/", views.api_hung_snapshots, name="api_hung_snapshots"),
    path("api/hung-snapshots/dump/", views.api_trigger_hung_dump, name="api_trigger_hung_dump"),
    path("api/hung-snapshots/check/", views.api_check_health_watchdog, name="api_check_health_watchdog"),

    # Overhead Audit Benchmarks
    path("api/benchmarks/", views.api_benchmarks, name="api_benchmarks"),
    path("api/benchmarks/run/", views.api_run_benchmark, name="api_run_benchmark"),
]
