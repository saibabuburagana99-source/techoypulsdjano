/**
 * Interactive zoomable, searchable SVG Flamegraph & Differential Flamegraph renderer
 * for TachyonPulse. Supports standard kind coloring and red/blue regression diff coloring.
 */
(function (global) {
  "use strict";

  const KIND_COLORS = {
    root: "#64748b",
    blocker: "#ef4444",
    async: "#38bdf8",
    thread: "#a78bfa",
    gc: "#f59e0b",
    native: "#94a3b8",
    python: "#34d399",
  };

  function diffColor(node) {
    if (!node || node.kind === "root") return "#64748b";
    const d = node.delta || 0;
    const base = node.baseline || 0;
    if (d === 0) return "#94a3b8";
    const ratio = base > 0 ? Math.min(Math.abs(d) / Math.max(base, 1), 1.5) / 1.5 : 1.0;
    if (d > 0) {
      // Regression: warm light red -> intense red
      const r = 239;
      const g = Math.round(180 - ratio * 120);
      const b = Math.round(160 - ratio * 110);
      return `rgb(${r},${g},${b})`;
    }
    // Improvement: cool light blue -> vibrant blue
    const r = Math.round(140 - ratio * 95);
    const g = Math.round(210 - ratio * 65);
    const b = 246;
    return `rgb(${r},${g},${b})`;
  }

  function ensureTooltip() {
    let tip = document.getElementById("fg-global-tooltip");
    if (!tip) {
      tip = document.createElement("div");
      tip.id = "fg-global-tooltip";
      tip.className = "fg-tooltip";
      document.body.appendChild(tip);
    }
    return tip;
  }

  class TachyonFlamegraph {
    constructor(containerId, options = {}) {
      this.container = document.getElementById(containerId);
      this.isDiff = Boolean(options.isDiff);
      this.rowHeight = options.rowHeight || 22;
      this.searchQuery = "";
      this.rootData = null;
      this.zoomNode = null;
    }

    setData(tree) {
      this.rootData = tree;
      this.zoomNode = tree;
      this.render();
    }

    setSearch(query) {
      this.searchQuery = (query || "").trim().toLowerCase();
      this.render();
    }

    resetZoom() {
      this.zoomNode = this.rootData;
      this.render();
    }

    render() {
      if (!this.container) return;
      if (!this.zoomNode || !this.zoomNode.value) {
        this.container.innerHTML = `<div class="empty-state">No stack samples available to render.</div>`;
        return;
      }

      const width = Math.max(this.container.clientWidth - 24, 640);
      const rootTotal = this.zoomNode.value || 1;
      const frames = [];
      let maxDepth = 0;

      const walk = (node, depth, xStart, availableWidth) => {
        if (availableWidth < 2) return;
        maxDepth = Math.max(maxDepth, depth);
        frames.push({ node, depth, x: xStart, w: availableWidth });
        let cursorX = xStart;
        const children = node.children || [];
        for (const ch of children) {
          const cw = (ch.value / Math.max(node.value, 1)) * availableWidth;
          if (cw >= 1.5) {
            walk(ch, depth + 1, cursorX, cw);
          }
          cursorX += cw;
        }
      };

      walk(this.zoomNode, 0, 0, width);

      const height = (maxDepth + 1) * (this.rowHeight + 1) + 12;
      const ns = "http://www.w3.org/2000/svg";
      const svg = document.createElementNS(ns, "svg");
      svg.setAttribute("width", String(width));
      svg.setAttribute("height", String(height));
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      svg.style.display = "block";

      const tip = ensureTooltip();

      for (const item of frames) {
        const { node, depth, x, w } = item;
        const y = depth * (this.rowHeight + 1);
        const g = document.createElementNS(ns, "g");
        g.setAttribute("class", "fg-frame");

        const rect = document.createElementNS(ns, "rect");
        rect.setAttribute("x", x.toFixed(1));
        rect.setAttribute("y", String(y));
        rect.setAttribute("width", Math.max(w - 1, 1).toFixed(1));
        rect.setAttribute("height", String(this.rowHeight));
        rect.setAttribute("rx", "2");

        const matchesSearch = this.searchQuery && node.name.toLowerCase().includes(this.searchQuery);
        let fill = this.isDiff ? diffColor(node) : (KIND_COLORS[node.kind] || "#34d399");
        if (matchesSearch) {
          fill = "#fde047";
        } else if (this.searchQuery) {
          rect.setAttribute("opacity", "0.3");
        }
        rect.setAttribute("fill", fill);
        g.appendChild(rect);

        if (w >= 42) {
          const text = document.createElementNS(ns, "text");
          text.setAttribute("x", (x + 5).toFixed(1));
          text.setAttribute("y", String(y + 15));
          const maxChars = Math.max(3, Math.floor((w - 8) / 6.7));
          const label = node.name.length > maxChars ? node.name.slice(0, maxChars - 1) + "…" : node.name;
          text.textContent = label;
          g.appendChild(text);
        }

        const pct = ((node.value / rootTotal) * 100).toFixed(2);
        g.addEventListener("mouseenter", (e) => {
          tip.style.display = "block";
          let html = `<div style="font-weight:700;font-family:var(--mono);word-break:break-all;margin-bottom:4px;color:#7dd3fc">${escapeHtml(node.name)}</div>`;
          if (this.isDiff) {
            const sign = node.delta > 0 ? "+" : "";
            const color = node.delta > 0 ? "#fca5a5" : (node.delta < 0 ? "#86efac" : "#cbd5e1");
            html += `<div>Baseline: <b>${node.baseline}</b> | Current: <b>${node.current}</b></div>`;
            html += `<div>Delta: <b style="color:${color}">${sign}${node.delta} (${sign}${node.delta_pct}%)</b></div>`;
          } else {
            html += `<div>Total: <b>${node.value}</b> samples (${pct}%) | Self: <b>${node.self || 0}</b></div>`;
            html += `<div>Kind: <b>${escapeHtml(node.kind || "python")}</b>${node.blocker_reason ? ` &bull; <span style="color:#fca5a5">${escapeHtml(node.blocker_reason)}</span>` : ""}</div>`;
          }
          html += `<div style="color:#8b9bb8;font-size:10.5px;margin-top:4px">Click to zoom in &bull; Reset Zoom to return</div>`;
          tip.innerHTML = html;
          positionTip(e, tip);
        });
        g.addEventListener("mousemove", (e) => positionTip(e, tip));
        g.addEventListener("mouseleave", () => { tip.style.display = "none"; });
        g.addEventListener("click", () => {
          tip.style.display = "none";
          this.zoomNode = node;
          this.render();
        });

        svg.appendChild(g);
      }

      this.container.innerHTML = "";
      this.container.appendChild(svg);
    }
  }

  function positionTip(e, tip) {
    const pad = 14;
    let left = e.clientX + pad;
    let top = e.clientY + pad;
    if (left + 440 > window.innerWidth) left = Math.max(10, e.clientX - 380);
    if (top + 130 > window.innerHeight) top = Math.max(10, e.clientY - 120);
    tip.style.left = left + "px";
    tip.style.top = top + "px";
  }

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  global.TachyonFlamegraph = TachyonFlamegraph;
})(window);
