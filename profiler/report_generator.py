"""Standalone exportable HTML performance report generator for TachyonPulse."""
from __future__ import annotations

import html
import json
from typing import Any

from .stack_parser import build_flamegraph_tree


def _base_report_css() -> str:
    return """
    :root { --bg: #0b0f19; --card: #121826; --border: #243047; --text: #e6edf3; --muted: #8b9bb4; --accent: #38bdf8; --red: #ef4444; --green: #22c55e; --amber: #f59e0b; }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: var(--bg); color: var(--text); padding: 28px; }
    .container { max-width: 1200px; margin: 0 auto; }
    .header { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 24px; }
    .brand { font-size: 22px; font-weight: 700; color: var(--accent); letter-spacing: -0.02em; }
    .subtitle { color: var(--muted); font-size: 13px; margin-top: 4px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px; margin-bottom: 24px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
    .kpi-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }
    .kpi-value { font-size: 24px; font-weight: 700; margin-top: 6px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-size: 11px; text-transform: uppercase; }
    code, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 99px; font-size: 11px; font-weight: 600; }
    .b-red { background: rgba(239,68,68,.18); color: #fca5a5; }
    .b-green { background: rgba(34,197,94,.18); color: #86efac; }
    .b-amber { background: rgba(245,158,11,.18); color: #fcd34d; }
    .b-blue { background: rgba(56,189,248,.18); color: #7dd3fc; }
    .fg-bar { height: 22px; display: flex; align-items: center; padding: 0 6px; margin: 1px 0; border-radius: 3px; font-size: 11px; color: #0b0f19; font-weight: 600; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    .fg-wrap { overflow-x: auto; }
    """


def render_snapshot_html_report(snapshot) -> str:
    """Return a self-contained HTML report for a ``ProfileSnapshot`` instance."""
    summary = snapshot.summary_json or {}
    top_funcs = summary.get("top_functions", [])
    blockers = summary.get("detected_blockers", [])
    tree = build_flamegraph_tree(snapshot.folded_stacks, root_name=snapshot.label)

    rows_html = "\n".join(
        f"<tr><td class='mono'>{html.escape(str(f['name']))}</td>"
        f"<td>{f['self_samples']}</td><td>{f['self_pct']}%</td>"
        f"<td>{f['total_samples']}</td><td>{f['total_pct']}%</td>"
        f"<td><span class='badge {'b-red' if f['kind']=='blocker' else 'b-blue'}'>{html.escape(str(f['kind']))}</span></td></tr>"
        for f in top_funcs[:20]
    ) or "<tr><td colspan='6'>No function samples captured.</td></tr>"

    blockers_html = "\n".join(
        f"<tr><td class='mono'>{html.escape(str(b.get('coroutine_name','')))}</td>"
        f"<td class='mono'>{html.escape(str(b.get('blocking_function','')))}</td>"
        f"<td>{html.escape(str(b.get('reason','')))}</td>"
        f"<td><span class='badge b-red'>{b.get('estimated_ms', 0)} ms</span></td></tr>"
        for b in blockers
    ) or "<tr><td colspan='4'>No blocking calls exceeded threshold.</td></tr>"

    tree_json = json.dumps(tree).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>TachyonPulse Report - {html.escape(snapshot.label)}</title>
<style>{_base_report_css()}</style>
</head>
<body>
<div class="container">
  <div class="header">
    <div>
      <div class="brand">TachyonPulse Performance Report</div>
      <div class="subtitle">{html.escape(snapshot.label)} | PID: {snapshot.pid or 'N/A'} | Rate: {html.escape(snapshot.sampling_rate)} | Async-aware: {snapshot.async_aware} | Captured: {snapshot.created_at.strftime('%Y-%m-%d %H:%M:%S UTC')}</div>
    </div>
    <span class="badge b-blue">{html.escape(snapshot.source)}</span>
  </div>
  <div class="grid">
    <div class="card"><div class="kpi-label">Total Samples</div><div class="kpi-value">{snapshot.total_samples}</div></div>
    <div class="card"><div class="kpi-label">Unique Stacks</div><div class="kpi-value">{snapshot.unique_stacks}</div></div>
    <div class="card"><div class="kpi-label">Threads</div><div class="kpi-value">{snapshot.thread_count}</div></div>
    <div class="card"><div class="kpi-label">Coroutines</div><div class="kpi-value">{snapshot.coroutine_count}</div></div>
    <div class="card"><div class="kpi-label">Event-Loop Blockers</div><div class="kpi-value" style="color:var(--amber)">{snapshot.blocker_count}</div></div>
  </div>
  <div class="card" style="margin-bottom:20px">
    <h3 style="margin-top:0">Interactive Flamegraph Summary</h3>
    <div id="fg" class="fg-wrap"></div>
  </div>
  <div class="card" style="margin-bottom:20px">
    <h3 style="margin-top:0">Detected Event-Loop Blockers</h3>
    <table><thead><tr><th>Coroutine</th><th>Blocking Frame</th><th>Reason</th><th>Est. Hold</th></tr></thead><tbody>{blockers_html}</tbody></table>
  </div>
  <div class="card">
    <h3 style="margin-top:0">Top Hotspot Functions</h3>
    <table><thead><tr><th>Function</th><th>Self</th><th>Self %</th><th>Total</th><th>Total %</th><th>Kind</th></tr></thead><tbody>{rows_html}</tbody></table>
  </div>
</div>
<script>
const tree = {tree_json};
const fg = document.getElementById('fg');
const colors = {{blocker:'#ef4444',async:'#38bdf8',thread:'#a78bfa',gc:'#f59e0b',native:'#94a3b8',python:'#34d399',root:'#64748b'}};
function render(node, depth, total) {{
  if (depth > 14 || !node) return;
  const pct = total ? Math.max((node.value / total) * 100, 0.4) : 100;
  if (pct < 1.2 && depth > 1) return;
  const el = document.createElement('div');
  el.className = 'fg-bar';
  el.style.marginLeft = (depth * 14) + 'px';
  el.style.width = Math.min(pct * 0.9, 98) + '%';
  el.style.background = colors[node.kind] || '#34d399';
  el.textContent = node.name + ' (' + node.value + ', ' + pct.toFixed(1) + '%)';
  el.title = el.textContent;
  fg.appendChild(el);
  (node.children || []).slice(0, 6).forEach(c => render(c, depth + 1, total));
}}
render(tree, 0, tree.value || 1);
</script>
</body>
</html>"""


def render_diff_html_report(diff_report) -> str:
    """Return a self-contained HTML report for a ``DiffReport`` instance."""
    regs = diff_report.regressions_json or []
    rows_html = "\n".join(
        f"<tr><td class='mono'>{html.escape(str(r['name']))}</td>"
        f"<td>{r['baseline_total']}</td><td>{r['current_total']}</td>"
        f"<td><span class='badge {'b-red' if r['delta']>0 else 'b-green'}'>{r['delta']:+d} ({r['delta_pct']:+.1f}%)</span></td>"
        f"<td>{html.escape(str(r['status']))}</td></tr>"
        for r in regs
    ) or "<tr><td colspan='5'>No differences found.</td></tr>"

    delta_color = "var(--red)" if diff_report.delta_samples > 0 else "var(--green)"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>TachyonPulse Diff Report - {html.escape(diff_report.label)}</title>
<style>{_base_report_css()}</style>
</head>
<body>
<div class="container">
  <div class="header">
    <div>
      <div class="brand">TachyonPulse Differential Regression Report</div>
      <div class="subtitle">{html.escape(diff_report.label)} | Baseline: {html.escape(diff_report.baseline.label)} &rarr; Current: {html.escape(diff_report.current.label)}</div>
    </div>
    <span class="badge {'b-red' if diff_report.delta_samples>0 else 'b-green'}">{diff_report.delta_pct:+.2f}%</span>
  </div>
  <div class="grid">
    <div class="card"><div class="kpi-label">Baseline Samples</div><div class="kpi-value">{diff_report.baseline_samples}</div></div>
    <div class="card"><div class="kpi-label">Current Samples</div><div class="kpi-value">{diff_report.current_samples}</div></div>
    <div class="card"><div class="kpi-label">Net Delta</div><div class="kpi-value" style="color:{delta_color}">{diff_report.delta_samples:+d}</div></div>
    <div class="card"><div class="kpi-label">Top Regression</div><div class="kpi-value" style="font-size:15px">{html.escape(diff_report.top_regression_func or 'None')}</div></div>
  </div>
  <div class="card">
    <h3 style="margin-top:0">Function Regressions &amp; Improvements</h3>
    <table><thead><tr><th>Function</th><th>Baseline</th><th>Current</th><th>Delta</th><th>Status</th></tr></thead><tbody>{rows_html}</tbody></table>
  </div>
</div>
</body>
</html>"""
