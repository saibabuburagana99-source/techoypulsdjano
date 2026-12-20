"""Database models for TachyonPulse APM & Async/Thread Profiler."""
from django.db import models


class ProfileTarget(models.Model):
    """A monitored live Python service (PID + optional health check URL)."""

    name = models.CharField(max_length=120)
    pid = models.IntegerField(null=True, blank=True)
    health_url = models.URLField(blank=True, default="")
    health_timeout_s = models.FloatField(default=2.0)
    blocker_threshold_ms = models.FloatField(default=20.0)
    watchdog_enabled = models.BooleanField(default=False)
    is_simulator = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.name} (PID={self.pid})"


class ProfileSnapshot(models.Model):
    """Captured profiling snapshot from Tachyon / profiling.sampling."""

    MODE_CHOICES = [
        ("wall", "Wall Clock"),
        ("cpu", "CPU"),
        ("gil", "GIL"),
        ("exception", "Exception"),
    ]
    ASYNC_MODE_CHOICES = [
        ("running", "Running Tasks Only"),
        ("all", "All Tasks (incl. Waiting)"),
    ]
    SOURCE_CHOICES = [
        ("tachyon", "Python 3.15 Tachyon (profiling.sampling)"),
        ("synthetic", "Simulated / Demo Capture"),
        ("upload", "Uploaded Folded Stacks"),
    ]

    label = models.CharField(max_length=160)
    target = models.ForeignKey(
        ProfileTarget,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="snapshots",
    )
    pid = models.IntegerField(null=True, blank=True)
    command_line = models.TextField(blank=True, default="")
    sampling_rate = models.CharField(max_length=32, default="1khz")
    duration_s = models.FloatField(default=3.0)
    async_aware = models.BooleanField(default=True)
    all_threads = models.BooleanField(default=True)
    mode = models.CharField(max_length=16, choices=MODE_CHOICES, default="wall")
    async_mode = models.CharField(max_length=16, choices=ASYNC_MODE_CHOICES, default="running")
    source = models.CharField(max_length=24, choices=SOURCE_CHOICES, default="tachyon")
    total_samples = models.IntegerField(default=0)
    unique_stacks = models.IntegerField(default=0)
    thread_count = models.IntegerField(default=0)
    coroutine_count = models.IntegerField(default=0)
    blocker_count = models.IntegerField(default=0)
    top_function = models.CharField(max_length=300, blank=True, default="")
    folded_stacks = models.TextField(blank=True, default="")
    binary_file_path = models.CharField(max_length=500, blank=True, default="")
    summary_json = models.JSONField(default=dict, blank=True)
    commit_tag = models.CharField(max_length=64, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.label} ({self.total_samples} samples)"


class BlockerEvent(models.Model):
    """Event-loop blocking incident detected via sys.monitoring or async stack sampling."""

    SEVERITY_CHOICES = [
        ("warning", "Warning"),
        ("critical", "Critical"),
    ]
    DETECTOR_CHOICES = [
        ("sys_monitoring", "sys.monitoring (PEP 669)"),
        ("tachyon_async", "Tachyon --async-aware"),
        ("watchdog", "Health Watchdog"),
    ]

    snapshot = models.ForeignKey(
        ProfileSnapshot,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blockers",
    )
    target = models.ForeignKey(
        ProfileTarget,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blockers",
    )
    coroutine_name = models.CharField(max_length=240)
    blocking_function = models.CharField(max_length=300)
    duration_ms = models.FloatField()
    threshold_ms = models.FloatField(default=20.0)
    severity = models.CharField(max_length=16, choices=SEVERITY_CHOICES, default="warning")
    detector = models.CharField(max_length=24, choices=DETECTOR_CHOICES, default="sys_monitoring")
    stack_trace = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.blocking_function} blocked {self.coroutine_name} ({self.duration_ms:.1f}ms)"


class DiffReport(models.Model):
    """Differential flamegraph comparison between Baseline (A) and Current (B) snapshots."""

    label = models.CharField(max_length=200)
    baseline = models.ForeignKey(
        ProfileSnapshot,
        on_delete=models.CASCADE,
        related_name="diff_as_baseline",
    )
    current = models.ForeignKey(
        ProfileSnapshot,
        on_delete=models.CASCADE,
        related_name="diff_as_current",
    )
    baseline_samples = models.IntegerField(default=0)
    current_samples = models.IntegerField(default=0)
    delta_samples = models.IntegerField(default=0)
    delta_pct = models.FloatField(default=0.0)
    top_regression_func = models.CharField(max_length=300, blank=True, default="")
    top_regression_delta = models.IntegerField(default=0)
    regressions_json = models.JSONField(default=list, blank=True)
    diff_tree_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.label}: {self.baseline.label} -> {self.current.label}"


class HungSnapshot(models.Model):
    """One-shot thread + coroutine dump triggered when a target health check times out."""

    TRIGGER_CHOICES = [
        ("watchdog_timeout", "Health Check Timeout"),
        ("manual", "Manual One-Shot Dump"),
    ]

    target = models.ForeignKey(
        ProfileTarget,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="hung_snapshots",
    )
    pid = models.IntegerField(null=True, blank=True)
    trigger = models.CharField(max_length=24, choices=TRIGGER_CHOICES, default="manual")
    health_url = models.URLField(blank=True, default="")
    response_time_ms = models.FloatField(null=True, blank=True)
    timeout_ms = models.FloatField(default=2000.0)
    error_reason = models.TextField(blank=True, default="")
    raw_dump = models.TextField()
    parsed_threads_json = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"HungDump PID={self.pid} ({self.trigger})"


class OverheadBenchmark(models.Model):
    """Mid-project overhead audit proving throughput degradation stays under 2%."""

    target_url = models.URLField()
    pid = models.IntegerField(null=True, blank=True)
    concurrency = models.IntegerField(default=8)
    duration_s = models.FloatField(default=4.0)
    baseline_rps = models.FloatField(default=0.0)
    profiled_rps = models.FloatField(default=0.0)
    overhead_pct = models.FloatField(default=0.0)
    baseline_p50_ms = models.FloatField(default=0.0)
    baseline_p95_ms = models.FloatField(default=0.0)
    baseline_p99_ms = models.FloatField(default=0.0)
    profiled_p50_ms = models.FloatField(default=0.0)
    profiled_p95_ms = models.FloatField(default=0.0)
    profiled_p99_ms = models.FloatField(default=0.0)
    baseline_requests = models.IntegerField(default=0)
    profiled_requests = models.IntegerField(default=0)
    passed_under_2pct = models.BooleanField(default=False)
    sampling_rate = models.CharField(max_length=32, default="1khz")
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        status = "PASS" if self.passed_under_2pct else "CHECK"
        return f"Overhead {self.overhead_pct:.2f}% [{status}] ({self.target_url})"
