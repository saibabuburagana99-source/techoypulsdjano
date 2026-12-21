import React, { useEffect, useRef } from "react";
import * as d3 from "d3";
import { flamegraph } from "d3-flame-graph";

const KIND_COLORS = {
  root: "#64748b",
  blocker: "#ef4444",
  async: "#38bdf8",
  thread: "#a78bfa",
  gc: "#f59e0b",
  native: "#94a3b8",
  python: "#34d399",
};

function getDiffColor(data) {
  if (!data || data.kind === "root") return "#64748b";
  const d = data.delta || 0;
  const base = data.baseline || 0;
  if (d === 0) return "#94a3b8";
  const ratio = base > 0 ? Math.min(Math.abs(d) / Math.max(base, 1), 1.5) / 1.5 : 1.0;
  if (d > 0) {
    const g = Math.round(180 - ratio * 120);
    const b = Math.round(160 - ratio * 110);
    return `rgb(239, ${g}, ${b})`;
  }
  const r = Math.round(140 - ratio * 95);
  const g = Math.round(210 - ratio * 65);
  return `rgb(${r}, ${g}, 246)`;
}

function cloneTree(node) {
  if (!node) return null;
  return {
    ...node,
    children: Array.isArray(node.children) ? node.children.map(cloneTree) : [],
  };
}

/**
 * Interactive React wrapper around d3-flame-graph.
 * Supports:
 *   - Zoom on click & reset via forwarded resetSignal
 *   - Live search highlighting via searchQuery
 *   - Standard kind coloring & differential red/blue regression coloring
 *   - Responsive width via ResizeObserver
 */
export default function D3FlameGraph({
  data,
  isDiff = false,
  searchQuery = "",
  resetSignal = 0,
  cellHeight = 22,
}) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);
  const widthRef = useRef(900);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const renderChart = () => {
      if (!data || !data.value) {
        el.innerHTML = "";
        chartRef.current = null;
        return;
      }

      const width = Math.max((el.clientWidth || 900) - 20, 480);
      widthRef.current = width;
      const rootTotal = data.value || 1;

      const chart = flamegraph()
        .width(width)
        .cellHeight(cellHeight)
        .transitionDuration(160)
        .minFrameSize(2)
        .selfValue(false)
        .inverted(false)
        .setColorMapper((d) => {
          const nd = d?.data || {};
          if (d?.highlight) return "#fde047";
          return isDiff ? getDiffColor(nd) : KIND_COLORS[nd.kind] || "#34d399";
        })
        .label((d) => {
          const nd = d?.data || {};
          if (isDiff) {
            const sign = nd.delta > 0 ? "+" : "";
            return `${nd.name} | base: ${nd.baseline ?? 0} | curr: ${nd.current ?? 0} | delta: ${sign}${nd.delta ?? 0} (${sign}${nd.delta_pct ?? 0}%)`;
          }
          const pct = ((nd.value / rootTotal) * 100).toFixed(2);
          const reason = nd.blocker_reason ? ` | BLOCKER: ${nd.blocker_reason}` : "";
          return `${nd.name} — ${nd.value} samples (${pct}%), self: ${nd.self ?? 0} [${nd.kind || "python"}]${reason}`;
        });

      el.innerHTML = "";
      const cloned = cloneTree(data);
      d3.select(el).datum(cloned).call(chart);
      chartRef.current = chart;

      if (searchQuery && searchQuery.trim()) {
        chart.search(searchQuery.trim());
      }
    };

    renderChart();

    const observer = new ResizeObserver((entries) => {
      const nextW = Math.max(Math.floor(entries[0].contentRect.width) - 20, 480);
      if (Math.abs(nextW - widthRef.current) > 40) {
        renderChart();
      }
    });
    observer.observe(el);

    return () => observer.disconnect();
  }, [data, isDiff, cellHeight]);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    if (searchQuery && searchQuery.trim()) {
      chart.search(searchQuery.trim());
    } else {
      chart.clear();
    }
  }, [searchQuery]);

  useEffect(() => {
    if (resetSignal > 0 && chartRef.current) {
      chartRef.current.resetZoom();
    }
  }, [resetSignal]);

  if (!data || !data.value) {
    return (
      <div className="fg-canvas empty-state">
        No stack samples available to render.
      </div>
    );
  }

  return <div className="fg-canvas d3-fg-host" ref={containerRef} />;
}
