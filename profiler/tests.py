"""Automated test suite for TachyonPulse Django APM & Async/Thread Profiler."""
import json

from django.test import Client, TestCase

from profiler.diff_engine import compute_differential_flamegraph
from profiler.event_loop_monitor import run_live_blocker_probe
from profiler.models import BlockerEvent, DiffReport, ProfileSnapshot
from profiler.sampler import generate_demo_folded_stacks
from profiler.stack_parser import (
    aggregate_folded_text,
    analyze_folded_stacks,
    build_flamegraph_tree,
    parse_folded_stacks,
    parse_rate_hz,
    parse_thread_dump,
)


class StackParserTests(TestCase):
    def test_parse_and_aggregate_folded(self):
        raw = "a;b;c 10\na;b;c 15\n# comment\n\na;d 5\n"
        stacks = parse_folded_stacks(raw)
        self.assertEqual(len(stacks), 3)
        agg = aggregate_folded_text(raw)
        self.assertIn("a;b;c 25", agg)
        self.assertIn("a;d 5", agg)

    def test_flamegraph_tree_and_blocker_detection(self):
        folded = generate_demo_folded_stacks("current", seed=1)
        tree = build_flamegraph_tree(folded, root_name="root")
        self.assertGreater(tree["value"], 1000)
        self.assertTrue(len(tree["children"]) > 0)

        summary = analyze_folded_stacks(folded, threshold_ms=20.0)
        self.assertGreater(summary["total_samples"], 1000)
        self.assertGreater(summary["blocker_count"], 0)
        reasons = " ".join(b["reason"] for b in summary["detected_blockers"])
        self.assertTrue("json.loads" in reasons or "time.sleep" in reasons)

    def test_parse_rate_hz(self):
        self.assertEqual(parse_rate_hz("1khz"), 1000.0)
        self.assertEqual(parse_rate_hz("2.5k"), 2500.0)
        self.assertEqual(parse_rate_hz("500hz"), 500.0)

    def test_parse_real_python315_tachyon_format(self):
        raw = "tid:29020;<task>:Task-1:0;app.py:route:8;__init__.py:loads:371;decoder.py:JSONDecoder.raw_decode:374 45\n"
        summary = analyze_folded_stacks(raw, threshold_ms=20.0, sampling_rate_hz=500.0)
        self.assertEqual(summary["thread_count"], 1)
        self.assertEqual(summary["coroutine_count"], 1)
        self.assertEqual(summary["blocker_count"], 1)
        self.assertIn("json.loads", summary["detected_blockers"][0]["reason"])

    def test_parse_thread_dump(self):
        dump = "Thread MainThread (id=1)\n  route_api\n  time.sleep(0.05)\nTask-Billing\n  coro_sync\n"
        sections = parse_thread_dump(dump)
        self.assertEqual(len(sections), 2)
        self.assertTrue(sections[0]["is_blocked"])
        self.assertEqual(sections[1]["kind"], "async")


class DiffEngineTests(TestCase):
    def test_differential_flamegraph_detects_regression(self):
        base = generate_demo_folded_stacks("baseline", seed=42)
        curr = generate_demo_folded_stacks("current", seed=99)
        diff = compute_differential_flamegraph(base, curr, root_name="A vs B")
        self.assertGreater(diff["current_samples"], diff["baseline_samples"])
        self.assertGreater(diff["delta_samples"], 0)
        self.assertTrue(diff["top_regression_func"])
        self.assertTrue(len(diff["regressions"]) > 0)
        self.assertEqual(diff["diff_tree"]["name"], "A vs B")


class SysMonitoringBlockerTests(TestCase):
    def test_live_sys_monitoring_detects_hidden_50ms_sleep(self):
        res = run_live_blocker_probe(threshold_ms=20.0, probe_type="sleep")
        self.assertGreaterEqual(res["count"], 1)
        max_ms = max(b["duration_ms"] for b in res["blockers"])
        self.assertGreaterEqual(max_ms, 40.0)


class DjangoApiTests(TestCase):
    def setUp(self):
        self.client = Client()

    def test_dashboard_renders(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "TachyonPulse")

    def test_status_and_processes(self):
        st = self.client.get("/api/status/")
        self.assertEqual(st.status_code, 200)
        data = st.json()
        self.assertIn("tachyon_available", data)
        self.assertIn("sys_monitoring_available", data)

        procs = self.client.get("/api/processes/")
        self.assertEqual(procs.status_code, 200)
        self.assertIsInstance(procs.json()["processes"], list)

    def test_demo_snapshots_flamegraph_diff_and_html_exports(self):
        res = self.client.post("/api/snapshots/demo/")
        self.assertEqual(res.status_code, 201)
        payload = res.json()
        curr_id = payload["current"]["id"]
        diff_id = payload["diff_id"]

        # Flamegraph JSON
        fg = self.client.get(f"/api/snapshots/{curr_id}/flamegraph/")
        self.assertEqual(fg.status_code, 200)
        self.assertGreater(fg.json()["tree"]["value"], 0)

        # Snapshot HTML export
        exp = self.client.get(f"/api/snapshots/{curr_id}/export/")
        self.assertEqual(exp.status_code, 200)
        self.assertIn("TachyonPulse Performance Report", exp.content.decode("utf-8"))

        # Diff detail & HTML export
        dd = self.client.get(f"/api/diffs/{diff_id}/")
        self.assertEqual(dd.status_code, 200)
        self.assertGreater(len(dd.json()["regressions"]), 0)

        dexp = self.client.get(f"/api/diffs/{diff_id}/export/")
        self.assertEqual(dexp.status_code, 200)
        self.assertIn("Differential Regression Report", dexp.content.decode("utf-8"))

    def test_upload_snapshot_and_manual_diff(self):
        r1 = self.client.post(
            "/api/snapshots/upload/",
            data=json.dumps({"label": "Base", "folded_stacks": "main;foo 100\nmain;bar 50\n"}),
            content_type="application/json",
        )
        r2 = self.client.post(
            "/api/snapshots/upload/",
            data=json.dumps({"label": "Curr", "folded_stacks": "main;foo 100\nmain;bar 200\nmain;json.loads 80\n"}),
            content_type="application/json",
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 201)

        rd = self.client.post(
            "/api/diffs/",
            data=json.dumps({"baseline_id": r1.json()["id"], "current_id": r2.json()["id"], "label": "Test Diff"}),
            content_type="application/json",
        )
        self.assertEqual(rd.status_code, 201)
        self.assertEqual(rd.json()["delta_samples"], 230)
        self.assertEqual(DiffReport.objects.count(), 1)
        self.assertEqual(ProfileSnapshot.objects.count(), 2)

    def test_blocker_probe_api_persists_events(self):
        res = self.client.post(
            "/api/blockers/run-probe/",
            data=json.dumps({"threshold_ms": 20.0, "probe_type": "sleep"}),
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(res.json()["count"], 1)
        self.assertGreaterEqual(BlockerEvent.objects.count(), 1)
