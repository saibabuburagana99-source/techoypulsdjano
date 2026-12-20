#!/usr/bin/env python3
"""TachyonPulse standalone CLI wrapper around Python 3.15 ``profiling.sampling`` (PEP 799).

Usage examples:
    python tachyon_cli.py attach <PID> --async-aware --all-threads -d 5 -r 1khz -o out.collapsed
    python tachyon_cli.py dump <PID> --async-aware --all-threads
    python tachyon_cli.py diff baseline.collapsed current.collapsed
    python tachyon_cli.py list
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

# Ensure project root is importable
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from profiler.sampler import attach_and_sample, dump_process_stack, list_python_processes  # noqa: E402
from profiler.diff_engine import compute_differential_flamegraph  # noqa: E402


def cmd_list(_args: argparse.Namespace) -> int:
    procs = list_python_processes()
    print(f"{'PID':>8}  {'THREADS':>7}  {'MEM MB':>8}  {'CPU%':>6}  CMDLINE")
    print("-" * 80)
    for p in procs:
        tag = " [SIM]" if p["is_simulator"] else (" [SELF]" if p["is_self"] else "")
        print(f"{p['pid']:>8}  {p['num_threads']:>7}  {p['memory_mb']:>8.1f}  {p['cpu_percent']:>6.1f}  {p['cmdline']}{tag}")
    return 0


def cmd_attach(args: argparse.Namespace) -> int:
    result = attach_and_sample(
        args.pid,
        duration_s=args.duration,
        sampling_rate=args.sampling_rate,
        all_threads=args.all_threads,
        async_aware=args.async_aware,
        mode=args.mode,
        async_mode=args.async_mode,
        native=args.native,
        blocker_threshold_ms=args.threshold_ms,
    )
    if not result.ok:
        print(f"[ERROR] {result.error}", file=sys.stderr)
        return 1
    if args.output:
        Path(args.output).write_text(result.folded_stacks, encoding="utf-8")
        print(f"Saved folded stacks to {args.output}")
    else:
        print(result.folded_stacks)
    print("\n--- Summary ---", file=sys.stderr)
    print(json.dumps({
        "total_samples": result.summary.get("total_samples"),
        "unique_stacks": result.summary.get("unique_stacks"),
        "top_function": result.summary.get("top_function"),
        "blocker_count": result.summary.get("blocker_count"),
        "detected_blockers": result.summary.get("detected_blockers"),
    }, indent=2), file=sys.stderr)
    return 0


def cmd_dump(args: argparse.Namespace) -> int:
    res = dump_process_stack(
        args.pid,
        all_threads=args.all_threads,
        async_aware=args.async_aware,
        async_mode=args.async_mode,
        native=args.native,
    )
    print(res["raw_dump"])
    return 0 if res["ok"] else 1


def cmd_diff(args: argparse.Namespace) -> int:
    base_text = Path(args.baseline).read_text(encoding="utf-8")
    curr_text = Path(args.current).read_text(encoding="utf-8")
    diff = compute_differential_flamegraph(base_text, curr_text)
    print(f"Baseline samples: {diff['baseline_samples']}")
    print(f"Current  samples: {diff['current_samples']}")
    print(f"Delta           : {diff['delta_samples']:+d} ({diff['delta_pct']:+.2f}%)")
    print("\nTop Regressions:")
    for r in diff["regressions"][:10]:
        print(f"  {r['delta']:+6d} ({r['delta_pct']:+6.1f}%)  {r['name']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TachyonPulse Python 3.15 Profiling CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List running Python processes")
    p_list.set_defaults(func=cmd_list)

    p_attach = sub.add_parser("attach", help="Attach to live Python PID and collect folded stacks")
    p_attach.add_argument("pid", type=int)
    p_attach.add_argument("-d", "--duration", type=float, default=3.0)
    p_attach.add_argument("-r", "--sampling-rate", default="1khz")
    p_attach.add_argument("-a", "--all-threads", action="store_true", default=False)
    p_attach.add_argument("--async-aware", action="store_true", default=False)
    p_attach.add_argument("--async-mode", choices=["running", "all"], default="running")
    p_attach.add_argument("--mode", choices=["wall", "cpu", "gil", "exception"], default="wall")
    p_attach.add_argument("--native", action="store_true", default=False)
    p_attach.add_argument("--threshold-ms", type=float, default=20.0)
    p_attach.add_argument("-o", "--output", default="")
    p_attach.set_defaults(func=cmd_attach)

    p_dump = sub.add_parser("dump", help="One-shot thread + coroutine dump")
    p_dump.add_argument("pid", type=int)
    p_dump.add_argument("-a", "--all-threads", action="store_true", default=False)
    p_dump.add_argument("--async-aware", action="store_true", default=True)
    p_dump.add_argument("--no-async-aware", dest="async_aware", action="store_false")
    p_dump.add_argument("--async-mode", choices=["running", "all"], default="all")
    p_dump.add_argument("--native", action="store_true", default=False)
    p_dump.set_defaults(func=cmd_dump)

    p_diff = sub.add_parser("diff", help="Diff two folded stack snapshot files")
    p_diff.add_argument("baseline")
    p_diff.add_argument("current")
    p_diff.set_defaults(func=cmd_diff)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
