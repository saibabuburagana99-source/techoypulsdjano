"""Django management command: python manage.py tachyon_dump <PID>."""
from django.core.management.base import BaseCommand
from profiler.models import HungSnapshot
from profiler.sampler import dump_process_stack


class Command(BaseCommand):
    help = "One-shot thread + async coroutine stack dump using Python 3.15 profiling.sampling dump."

    def add_arguments(self, parser):
        parser.add_argument("pid", type=int)

    def handle(self, *args, **options):
        pid = options["pid"]
        res = dump_process_stack(pid, all_threads=True, async_aware=True, async_mode="all")
        snap = HungSnapshot.objects.create(
            pid=pid,
            trigger="manual",
            error_reason="CLI one-shot dump",
            raw_dump=res["raw_dump"],
            parsed_threads_json=res["parsed_threads"],
        )
        self.stdout.write(res["raw_dump"])
        self.stdout.write(self.style.SUCCESS(f"Stored HungSnapshot #{snap.id}"))
