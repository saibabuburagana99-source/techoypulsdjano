"""Folded-stack parser and async-aware flamegraph tree compiler for TachyonPulse.

Handles standard OS thread stacks and Python 3.15 Tachyon ``--async-aware``
task/coroutine chains, converting raw folded stacks into:
  - D3-flame-graph-compatible JSON trees (``name``, ``value``, ``self``, ``kind``, ``children``)
  - Top-function hotspots (self & total samples)
  - Automatic detection of rogue synchronous blocking calls inside async frames
"""
from __future__ import annotations

from collections import Counter, defaultdict
import re
from typing import Any

# Common synchronous calls that stall an asyncio event loop when invoked in async def
BLOCKING_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\btime\.sleep\b|<built-in function sleep>|\bsleep\b.*time"), "Blocking time.sleep()"),
    (re.compile(r"\bjson\.loads\b|\b_json\.scanstring\b|\braw_decode\b|\bJSONDecoder\b|\b__init__\.py:loads\b"), "Synchronous json.loads()"),
    (re.compile(r"\brequests\.(get|post|put|delete|request)\b|\burllib\.request\b"), "Blocking HTTP I/O"),
    (re.compile(r"\bsubprocess\.(run|check_output|Popen|call)\b"), "Blocking subprocess call"),
    (re.compile(r"\bsqlite3\b|\bpsycopg\b.*execute|\bcursor\.execute\b"), "Blocking DB query"),
    (re.compile(r"\bhashlib\.pbkdf2_hmac\b|\bbcrypt\b|\bheavy_cpu\b|\bprime_sieve\b|\bbusy_compute\b"), "CPU-bound sync loop"),
    (re.compile(r"\bopen\(|\bBufferedReader\.read\b|\bFileIO\.read\b"), "Blocking file I/O"),
]

ASYNC_MARKERS = (
    "Task-",
    "asyncio",
    "coro",
    "coroutine",
    "async_def",
    "gather",
    "handle_request",
    "endpoint",
    "route_",
)


def classify_frame(frame: str) -> str:
    """Classify a frame for color-coding in the flamegraph UI."""
    lower = frame.lower()
    if "<gc>" in lower:
        return "gc"
    if "<native>" in lower:
        return "native"
    for pattern, _ in BLOCKING_PATTERNS:
        if pattern.search(frame):
            return "blocker"
    if frame.startswith("Task-") or frame.startswith("[task:") or frame.startswith("<task>:") or "await:" in lower:
        return "async"
    if frame.startswith("Thread-") or frame.startswith("[thread:") or frame.startswith("tid:"):
        return "thread"
    if any(m.lower() in lower for m in ("asyncio", "starlette", "uvicorn", "fastapi")):
        return "async"
    return "python"


def match_blocker_reason(frame: str) -> str | None:
    for pattern, reason in BLOCKING_PATTERNS:
        if pattern.search(frame):
            return reason
    return None


def parse_folded_stacks(folded_text: str) -> list[tuple[list[str], int]]:
    """Parse ``frame1;frame2;frame3 COUNT`` lines into structured stack tuples."""
    parsed: list[tuple[list[str], int]] = []
    for raw_line in (folded_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # Match trailing whitespace + integer count
        parts = line.rsplit(None, 1)
        if len(parts) != 2:
            continue
        stack_str, count_str = parts
        try:
            count = int(count_str)
        except ValueError:
            continue
        if count <= 0:
            continue
        frames = [f.strip() for f in stack_str.split(";") if f.strip()]
        if frames:
            parsed.append((frames, count))
    return parsed


def aggregate_folded_text(folded_text: str) -> str:
    """Deduplicate and aggregate identical folded stack lines, sorted descending."""
    counts: Counter[str] = Counter()
    for frames, count in parse_folded_stacks(folded_text):
        counts[";".join(frames)] += count
    lines = [f"{stack} {count}" for stack, count in counts.most_common()]
    return "\n".join(lines)


def build_flamegraph_tree(folded_text: str, root_name: str = "all") -> dict[str, Any]:
    """Build a D3-flame-graph-compatible nested dict from folded stack text."""
    stacks = parse_folded_stacks(folded_text)
    root: dict[str, Any] = {
        "name": root_name,
        "value": 0,
        "self": 0,
        "kind": "root",
        "blocker_reason": None,
        "children_map": {},
    }

    for frames, count in stacks:
        root["value"] += count
        node = root
        for idx, frame in enumerate(frames):
            cmap = node["children_map"]
            child = cmap.get(frame)
            if child is None:
                child = {
                    "name": frame,
                    "value": 0,
                    "self": 0,
                    "kind": classify_frame(frame),
                    "blocker_reason": match_blocker_reason(frame),
                    "children_map": {},
                }
                cmap[frame] = child
            child["value"] += count
            if idx == len(frames) - 1:
                child["self"] += count
            node = child

    def finalize(n: dict[str, Any]) -> dict[str, Any]:
        children = [finalize(c) for c in n.pop("children_map").values()]
        children.sort(key=lambda c: c["value"], reverse=True)
        n["children"] = children
        return n

    return finalize(root)


def analyze_folded_stacks(
    folded_text: str,
    threshold_ms: float = 20.0,
    sampling_rate_hz: float = 1000.0,
) -> dict[str, Any]:
    """Compute summary metrics, top hotspots, threads, coroutines, and detected blockers."""
    stacks = parse_folded_stacks(folded_text)
    total_samples = 0
    self_counts: Counter[str] = Counter()
    total_counts: Counter[str] = Counter()
    threads: set[str] = set()
    coroutines: set[str] = set()
    blocker_hits: dict[tuple[str, str], dict[str, Any]] = {}

    sample_ms = 1000.0 / max(sampling_rate_hz, 1.0)

    for frames, count in stacks:
        total_samples += count
        seen_in_stack: set[str] = set()
        stack_has_async = False
        stack_coro = "MainEventLoop"
        for frame in frames:
            if frame.startswith("[thread:") or frame.startswith("Thread-") or frame.startswith("tid:"):
                threads.add(frame)
            if frame.startswith("[task:") or frame.startswith("Task-") or frame.startswith("<task>:") or "await:" in frame.lower():
                coroutines.add(frame)
                stack_has_async = True
                stack_coro = frame
            elif any(m in frame for m in ("asyncio", "async ", "route_", "api_", "endpoint")):
                stack_has_async = True
                if stack_coro == "MainEventLoop":
                    stack_coro = frame

            if frame not in seen_in_stack:
                total_counts[frame] += count
                seen_in_stack.add(frame)

        leaf = frames[-1]
        self_counts[leaf] += count

        # Detect synchronous blocking frames inside async call stacks
        if stack_has_async:
            for frame in reversed(frames):
                reason = match_blocker_reason(frame)
                if reason:
                    key = (stack_coro, frame)
                    est_ms = count * sample_ms
                    entry = blocker_hits.get(key)
                    if entry is None:
                        entry = {
                            "coroutine_name": stack_coro,
                            "blocking_function": frame,
                            "reason": reason,
                            "samples": 0,
                            "estimated_ms": 0.0,
                            "stack_trace": "\n  -> ".join(frames[-8:]),
                        }
                        blocker_hits[key] = entry
                    entry["samples"] += count
                    entry["estimated_ms"] += est_ms
                    break

    top_functions = []
    for func, total in total_counts.most_common(25):
        self_val = self_counts.get(func, 0)
        top_functions.append(
            {
                "name": func,
                "self_samples": self_val,
                "total_samples": total,
                "self_pct": round((self_val / total_samples) * 100.0, 2) if total_samples else 0.0,
                "total_pct": round((total / total_samples) * 100.0, 2) if total_samples else 0.0,
                "kind": classify_frame(func),
            }
        )

    detected_blockers = []
    for hit in sorted(blocker_hits.values(), key=lambda x: x["samples"], reverse=True):
        # Flag if estimated blocking time >= threshold or significant sample share
        share_pct = (hit["samples"] / total_samples * 100.0) if total_samples else 0.0
        if hit["estimated_ms"] >= threshold_ms or share_pct >= 3.0:
            hit["estimated_ms"] = round(max(hit["estimated_ms"], threshold_ms + 1.0 if share_pct >= 3.0 else 0.0), 2)
            hit["share_pct"] = round(share_pct, 2)
            hit["severity"] = "critical" if hit["estimated_ms"] >= max(threshold_ms * 2.5, 50.0) else "warning"
            detected_blockers.append(hit)

    top_func_name = self_counts.most_common(1)[0][0] if self_counts else ""
    return {
        "total_samples": total_samples,
        "unique_stacks": len(stacks),
        "thread_count": max(len(threads), 1 if total_samples else 0),
        "coroutine_count": len(coroutines),
        "blocker_count": len(detected_blockers),
        "top_function": top_func_name,
        "top_functions": top_functions,
        "detected_blockers": detected_blockers,
        "threads": sorted(threads),
        "coroutines": sorted(coroutines)[:40],
    }


def parse_rate_hz(rate: str | int | float) -> float:
    """Convert sampling rate strings like ``1khz``, ``500``, ``2.5k`` to Hz."""
    if isinstance(rate, (int, float)):
        return float(rate)
    s = str(rate).strip().lower()
    multiplier = 1.0
    if s.endswith("khz"):
        multiplier = 1000.0
        s = s[:-3]
    elif s.endswith("hz"):
        s = s[:-2]
    elif s.endswith("k"):
        multiplier = 1000.0
        s = s[:-1]
    try:
        return max(float(s) * multiplier, 1.0)
    except ValueError:
        return 1000.0


def parse_thread_dump(raw_dump: str) -> list[dict[str, Any]]:
    """Parse output of ``python -m profiling.sampling dump`` into structured thread/task cards."""
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    header_re = re.compile(r"^(Thread|Task|Coroutine|MainThread)\b", re.IGNORECASE)

    for line in (raw_dump or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if header_re.match(stripped) or stripped.startswith("==="):
            if current and current["frames"]:
                sections.append(current)
            current = {
                "title": stripped.strip("= "),
                "kind": "async" if "task" in stripped.lower() or "coro" in stripped.lower() else "thread",
                "frames": [],
                "is_blocked": False,
            }
            continue
        if current is None:
            current = {
                "title": "Main Stack Snapshot",
                "kind": "thread",
                "frames": [],
                "is_blocked": False,
            }
        if match_blocker_reason(stripped):
            current["is_blocked"] = True
        current["frames"].append(stripped)

    if current and current["frames"]:
        sections.append(current)

    if not sections and (raw_dump or "").strip():
        sections.append(
            {
                "title": "Raw Process Traceback",
                "kind": "thread",
                "frames": [ln for ln in raw_dump.splitlines() if ln.strip()],
                "is_blocked": any(match_blocker_reason(ln) for ln in raw_dump.splitlines()),
            }
        )
    return sections
