"""Differential Flamegraph Compiler for TachyonPulse.

Compares Baseline Snapshot A (e.g., Commit A) against Current Snapshot B
(e.g., Commit B) from folded stack traces, computing:
  - Per-function sample deltas (self & total) and percentage regressions
  - Differential flamegraph tree JSON where every frame carries ``baseline``,
    ``current``, ``delta``, and ``delta_pct`` for red/blue regression coloring.

Optimized pure-Python implementation with an optional Rust crate blueprint
in ``native_diff/`` for PyO3 acceleration when Cargo is installed.
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from .stack_parser import classify_frame, parse_folded_stacks


def compute_differential_flamegraph(
    baseline_folded: str,
    current_folded: str,
    root_name: str = "diff: all",
    max_regressions: int = 30,
) -> dict[str, Any]:
    """Compile a differential flamegraph and regression table from two folded stack strings."""
    base_stacks = parse_folded_stacks(baseline_folded)
    curr_stacks = parse_folded_stacks(current_folded)

    base_total = sum(c for _, c in base_stacks)
    curr_total = sum(c for _, c in curr_stacks)

    base_func_total: Counter[str] = Counter()
    curr_func_total: Counter[str] = Counter()
    base_func_self: Counter[str] = Counter()
    curr_func_self: Counter[str] = Counter()

    def build_node(name: str) -> dict[str, Any]:
        return {
            "name": name,
            "baseline": 0,
            "current": 0,
            "self_baseline": 0,
            "self_current": 0,
            "value": 0,
            "self": 0,
            "delta": 0,
            "delta_pct": 0.0,
            "kind": "root" if name == root_name else classify_frame(name),
            "children_map": {},
        }

    root = build_node(root_name)
    root["baseline"] = base_total
    root["current"] = curr_total

    def insert_stacks(stacks: list[tuple[list[str], int]], field_key: str, self_key: str, func_tot: Counter[str], func_self: Counter[str]):
        for frames, count in stacks:
            seen: set[str] = set()
            node = root
            for idx, frame in enumerate(frames):
                if frame not in seen:
                    func_tot[frame] += count
                    seen.add(frame)
                cmap = node["children_map"]
                child = cmap.get(frame)
                if child is None:
                    child = build_node(frame)
                    cmap[frame] = child
                child[field_key] += count
                if idx == len(frames) - 1:
                    child[self_key] += count
                    func_self[frame] += count
                node = child

    insert_stacks(base_stacks, "baseline", "self_baseline", base_func_total, base_func_self)
    insert_stacks(curr_stacks, "current", "self_current", curr_func_total, curr_func_self)

    def finalize(node: dict[str, Any]) -> dict[str, Any]:
        b = node["baseline"]
        c = node["current"]
        delta = c - b
        # Width in flamegraph represents the current footprint (or baseline if removed)
        node["value"] = max(c, b, 1) if (c or b) else 0
        node["self"] = max(node["self_current"], node["self_baseline"])
        node["delta"] = delta
        if b > 0:
            node["delta_pct"] = round((delta / b) * 100.0, 2)
        else:
            node["delta_pct"] = 100.0 if c > 0 else 0.0
        children = [finalize(ch) for ch in node.pop("children_map").values()]
        children.sort(key=lambda x: x["value"], reverse=True)
        node["children"] = children
        return node

    diff_tree = finalize(root)

    # Function-level regression/improvement table
    all_funcs = set(base_func_total.keys()) | set(curr_func_total.keys())
    regressions: list[dict[str, Any]] = []
    for fn in all_funcs:
        if fn.startswith("[thread:") or fn.startswith("[task:"):
            continue
        b_tot = base_func_total.get(fn, 0)
        c_tot = curr_func_total.get(fn, 0)
        b_self = base_func_self.get(fn, 0)
        c_self = curr_func_self.get(fn, 0)
        delta = c_tot - b_tot
        self_delta = c_self - b_self
        if delta == 0 and self_delta == 0:
            continue
        delta_pct = round((delta / b_tot) * 100.0, 2) if b_tot > 0 else 100.0
        status = "new" if b_tot == 0 else ("removed" if c_tot == 0 else ("regression" if delta > 0 else "improvement"))
        regressions.append(
            {
                "name": fn,
                "baseline_total": b_tot,
                "current_total": c_tot,
                "baseline_self": b_self,
                "current_self": c_self,
                "delta": delta,
                "self_delta": self_delta,
                "delta_pct": delta_pct,
                "status": status,
                "kind": classify_frame(fn),
            }
        )

    # Sort biggest positive regressions first, then largest absolute change
    regressions.sort(key=lambda r: (r["delta"], abs(r["self_delta"])), reverse=True)

    overall_delta = curr_total - base_total
    overall_pct = round((overall_delta / base_total) * 100.0, 2) if base_total > 0 else (100.0 if curr_total > 0 else 0.0)
    top_reg = regressions[0] if regressions and regressions[0]["delta"] > 0 else None

    return {
        "baseline_samples": base_total,
        "current_samples": curr_total,
        "delta_samples": overall_delta,
        "delta_pct": overall_pct,
        "top_regression_func": top_reg["name"] if top_reg else "",
        "top_regression_delta": top_reg["delta"] if top_reg else 0,
        "regressions": regressions[:max_regressions],
        "improvements": sorted(
            [r for r in regressions if r["delta"] < 0],
            key=lambda r: r["delta"],
        )[:15],
        "diff_tree": diff_tree,
    }
