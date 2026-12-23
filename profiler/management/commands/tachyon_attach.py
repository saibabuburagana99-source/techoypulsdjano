"""Django management command: python manage.py tachyon_attach <PID>."""
from django.core.management.base import BaseCommand, CommandError
from profiler.models import ProfileSnapshot
from profiler.sampler import attach_and_sample


class Command(BaseCommand):
    help = "Attach Python 3.15 Tachyon (profiling.sampling) to a live PID and store snapshot in Django DB."

    def add_arguments(self, parser):
        parser.add_argument("pid", type=int)
        parser.add_argument("-d", "--duration", type=float, default=3.0)
        parser.add_argument("-r", "--sampling-rate", default="1khz")
        parser.add_argument("--async-aware", action="store_true", default=True)
        parser.add_argument("--all-threads", action="store_true", default=True)
        parser.add_argument("--label", default="")

    def handle(self, *args, **options):
        pid = options["pid"]
        res = attach_and_sample(
            pid,
            duration_s=options["duration"],
            sampling_rate=options["sampling_rate"],
            async_aware=options["async_aware"],
            all_threads=options["all_threads"],
        )
        if not res.ok:
                    raise CommandError(res.error)
                summary = res.summary
                snap = ProfileSnapshot.objects.create(
                    label=options["label"] or f"CLI Attach PID {pid}",
                    pid=pid,
                    command_line=res.command_line,
                    sampling_rate=options["sampling_rate"],
                    duration_s=options["duration"],
                    async_aware=options["async_aware"],
                    all_threads=options["all_threads"],
                    total_samples=summary.get("total_samples", 0),
                    unique_stacks=summary.get("unique_stacks", 0),
                    thread_count=summary.get("thread_count", 0),
                    coroutine_count=summary.get("coroutine_count", 0),
                    blocker_count=summary.get("blocker_count", 0),
                    top_function=summary.get("top_function", ""),
                    folded_stacks=res.folded_stacks,
                    summary_json=summary,
                )
                self.stdout.write(self.style.SUCCESS(f"Saved snapshot #{snap.id}: {snap.total_samples} samples, top={snap.top_function}"))
        