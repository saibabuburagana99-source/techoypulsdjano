"""Django management command: python manage.py tachyon_benchmark <URL>."""
from django.core.management.base import BaseCommand
from profiler.benchmark import run_overhead_audit
from profiler.models import OverheadBenchmark


class Command(BaseCommand):
    help = "Benchmark target HTTP endpoint with and without TachyonPulse attached (<2% overhead audit)."

    def add_arguments(self, parser):
        parser.add_argument("url")
        parser.add_argument("--pid", type=int, default=None)
        parser.add_argument("--duration", type=float, default=3.0)
        parser.add_argument("--concurrency", type=int, default=8)
        parser.add_argument("--rate", default="1khz")

    def handle(self, *args, **options):
        res = run_overhead_audit(
            options["url"],
            pid=options["pid"],
            duration_s=options["duration"],
            concurrency=options["concurrency"],
            sampling_rate=options["rate"],
        )
        b = OverheadBenchmark.objects.create(**res)
        status = "PASS (<2%)" if b.passed_under_2pct else "CHECK (>=2%)"
        self.stdout.write(
            f"Benchmark #{b.id}: Baseline={b.baseline_rps} RPS | Profiled={b.profiled_rps} RPS | Overhead={b.overhead_pct}% [{status}]"
        )
