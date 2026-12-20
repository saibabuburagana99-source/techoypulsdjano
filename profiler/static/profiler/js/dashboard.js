/* TachyonPulse APM Dashboard Controller */
(function () {
  "use strict";

  const state = {
    snapshots: [],
    diffs: [],
    selectedSnapshotId: null,
    selectedDiffId: null,
    ws: null,
    liveTimer: null,
    liveTicks: 0,
  };

  let mainFG = null;
  let liveFG = null;
  let diffFG = null;

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function toast(msg, kind = "info") {
    const wrap = $("toast-container");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    wrap.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  // ---------------- Tab Navigation ----------------
  function initTabs() {
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.tab;
        document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        const pane = $(`tab-${target}`);
        if (pane) pane.classList.add("active");
        if (target === "overview" && mainFG) mainFG.render();
        if (target === "live" && liveFG) liveFG.render();
        if (target === "diff" && diffFG) diffFG.render();
      });
    });
  }

  // ---------------- Status & Process Discovery ----------------
  async function refreshStatus() {
    try {
      const s = await api("/api/status/");
      $("kpi-snapshots").textContent = s.counts.snapshots;
      $("kpi-blockers").textContent = s.counts.blockers;
      $("kpi-hung").textContent = s.counts.hung_snapshots;
      $("kpi-diffs").textContent = s.counts.diffs;
      $("badge-blockers").textContent = s.counts.blockers;
      $("badge-hung").textContent = s.counts.hung_snapshots;
      updateSimulatorBadge(s.simulator);
    } catch (e) {
      console.error(e);
    }
  }

  function updateSimulatorBadge(sim) {
    const running = sim && sim.running;
    const dot = $("sim-dot");
    const label = $("sim-status-text");
    const pidLabel = $("sim-pid-label");
    if (dot) dot.className = "dot " + (running ? (sim.healthy ? "green" : "amber") : "red");
    if (label) label.textContent = running ? (sim.healthy ? "Running (Healthy)" : "Running (Hung/Busy)") : "Stopped";
    if (pidLabel) pidLabel.textContent = running ? `PID ${sim.pid}` : "—";
    if ($("btn-sim-start")) $("btn-sim-start").disabled = Boolean(running);
    if ($("btn-sim-stop")) $("btn-sim-stop").disabled = !running;
    if (running && $("attach-pid") && !$("attach-pid").value) {
      $("attach-pid").value = sim.pid;
    }
    if (running && $("live-pid") && !$("live-pid").value) {
      $("live-pid").value = sim.pid;
    }
    if (running && $("hung-pid") && !$("hung-pid").value) {
      $("hung-pid").value = sim.pid;
    }
  }

  async function refreshProcesses() {
    try {
      const data = await api("/api/processes/");
      const tbody = $("process-table-body");
      if (!data.processes.length) {
        tbody.innerHTML = `<tr><td colspan="6" class="empty-state">No Python processes discovered.</td></tr>`;
        return;
      }
      tbody.innerHTML = data.processes
        .map((p) => {
          const tag = p.is_simulator ? `<span class="badge b-green">SIMULATOR</span>` : (p.is_self ? `<span class="badge b-purple">DASHBOARD</span>` : `<span class="badge b-blue">PY</span>`);
          return `<tr>
            <td class="mono"><b>${p.pid}</b></td>
            <td>${tag}</td>
            <td>${p.num_threads}</td>
            <td>${p.memory_mb} MB</td>
            <td class="mono truncate" title="${esc(p.cmdline)}">${esc(p.cmdline)}</td>
            <td>
              <button class="btn btn-sm btn-primary" onclick="window.TP.selectPid(${p.pid})">Attach</button>
              <button class="btn btn-sm" onclick="window.TP.dumpPid(${p.pid})">Dump</button>
            </td>
          </tr>`;
        })
        .join("");
    } catch (e) {
      toast("Failed to list processes: " + e.message, "error");
    }
  }

  // ---------------- Snapshots & Main Flamegraph ----------------
  async function refreshSnapshots() {
    try {
      const data = await api("/api/snapshots/");
      state.snapshots = data.snapshots || [];

      const tbody = $("snapshots-table-body");
      if (!state.snapshots.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="empty-state">No snapshots yet. Click <b>Load Commit A vs B Demo</b> or attach to a live Python PID.</td></tr>`;
      } else {
        tbody.innerHTML = state.snapshots
          .map((s) => {
            const active = s.id === state.selectedSnapshotId ? "style='background:rgba(56,189,248,0.08)'" : "";
            return `<tr ${active}>
              <td><b>${esc(s.label)}</b><div class="mono" style="color:var(--muted);font-size:11px">${esc(s.commit_tag || s.source)}</div></td>
              <td class="mono">${s.pid || "—"}</td>
              <td><b>${s.total_samples}</b></td>
              <td>${s.thread_count}T / ${s.coroutine_count}C</td>
              <td>${s.blocker_count > 0 ? `<span class="badge b-red">${s.blocker_count}</span>` : `<span class="badge b-green">0</span>`}</td>
              <td class="mono truncate" style="max-width:200px">${esc(s.top_function || "—")}</td>
              <td style="white-space:nowrap">
                <button class="btn btn-sm btn-primary" onclick="window.TP.loadSnapshot(${s.id})">View</button>
                <a class="btn btn-sm" href="/api/snapshots/${s.id}/export/">HTML</a>
                <button class="btn btn-sm btn-danger" onclick="window.TP.deleteSnapshot(${s.id})">×</button>
              </td>
            </tr>`;
          })
          .join("");
      }

      // Populate Diff selectors
      const opts = state.snapshots.map((s) => `<option value="${s.id}">#${s.id} - ${esc(s.label)} (${s.total_samples})</option>`).join("");
      $("diff-base-select").innerHTML = opts;
      $("diff-curr-select").innerHTML = opts;
      if (state.snapshots.length >= 2) {
        $("diff-base-select").value = String(state.snapshots[1].id);
        $("diff-curr-select").value = String(state.snapshots[0].id);
      }

      if (!state.selectedSnapshotId && state.snapshots.length > 0) {
        await loadSnapshot(state.snapshots[0].id);
      }
    } catch (e) {
      toast("Failed to load snapshots: " + e.message, "error");
    }
  }

  async function loadSnapshot(id) {
    try {
      state.selectedSnapshotId = id;
      const data = await api(`/api/snapshots/${id}/flamegraph/`);
      const s = data.snapshot;
      $("fg-active-label").textContent = `${s.label} — ${s.total_samples} samples | ${s.thread_count} threads | ${s.coroutine_count} coroutines`;
      $("fg-export-link").href = `/api/snapshots/${s.id}/export/`;
      $("fg-export-link").style.display = "inline-flex";
      mainFG.setData(data.tree);

      const hotspots = (s.summary && s.summary.top_functions) || [];
      $("hotspot-table-body").innerHTML = hotspots.slice(0, 12).map((h) => `
        <tr>
          <td class="mono truncate" title="${esc(h.name)}">${esc(h.name)}</td>
          <td>${h.self_samples} (${h.self_pct}%)</td>
          <td>${h.total_samples} (${h.total_pct}%)</td>
          <td><span class="badge ${h.kind === "blocker" ? "b-red" : "b-blue"}">${esc(h.kind)}</span></td>
        </tr>`).join("") || `<tr><td colspan="4" class="empty-state">No hotspot rows.</td></tr>`;

      refreshSnapshotsListHighlight();
    } catch (e) {
      toast("Failed to render flamegraph: " + e.message, "error");
    }
  }

  function refreshSnapshotsListHighlight() {
    // lightweight visual refresh skipped to avoid loop; reload works cleanly
  }

  async function deleteSnapshot(id) {
    await api(`/api/snapshots/${id}/`, { method: "DELETE" });
    if (state.selectedSnapshotId === id) state.selectedSnapshotId = null;
    toast("Snapshot deleted", "success");
    await refreshSnapshots();
    await refreshStatus();
  }

  async function handleAttachSubmit(e) {
    e.preventDefault();
    const btn = $("btn-attach-submit");
    btn.disabled = true;
    btn.textContent = "Sampling PID...";
    try {
      const payload = {
        pid: Number($("attach-pid").value),
        label: $("attach-label").value,
        sampling_rate: $("attach-rate").value,
        duration_s: Number($("attach-duration").value),
        mode: $("attach-mode").value,
        async_mode: $("attach-async-mode").value,
        async_aware: $("attach-async-aware").checked,
        all_threads: $("attach-all-threads").checked,
        native: $("attach-native").checked,
        commit_tag: $("attach-commit").value,
      };
      const snap = await api("/api/snapshots/attach/", { method: "POST", body: JSON.stringify(payload) });
      toast(`Captured ${snap.total_samples} samples from PID ${snap.pid}!`, "success");
      state.selectedSnapshotId = snap.id;
      await refreshSnapshots();
      await loadSnapshot(snap.id);
      await refreshBlockers();
      await refreshStatus();
    } catch (err) {
      toast("Attach failed: " + err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Attach & Sample PID";
    }
  }

  async function createDemoSnapshots() {
    try {
      const res = await api("/api/snapshots/demo/", { method: "POST" });
      toast("Loaded Commit A (Baseline) vs Commit B (Regression) demo!", "success");
      await refreshSnapshots();
      await loadSnapshot(res.current.id);
      await refreshDiffs();
      await loadDiff(res.diff_id);
      await refreshBlockers();
      await refreshStatus();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  // ---------------- Differential Flamegraph ----------------
  async function refreshDiffs() {
    const data = await api("/api/diffs/");
    state.diffs = data.diffs || [];
    const tbody = $("diffs-list-body");
    tbody.innerHTML = state.diffs.map((d) => `
      <tr>
        <td><b>${esc(d.label)}</b></td>
        <td>${d.baseline_samples} &rarr; ${d.current_samples}</td>
        <td><span class="badge ${d.delta_samples > 0 ? "b-red" : "b-green"}">${d.delta_samples >= 0 ? "+" : ""}${d.delta_samples} (${d.delta_pct >= 0 ? "+" : ""}${d.delta_pct}%)</span></td>
        <td class="mono truncate" style="max-width:220px">${esc(d.top_regression_func || "—")}</td>
        <td style="white-space:nowrap">
          <button class="btn btn-sm btn-primary" onclick="window.TP.loadDiff(${d.id})">Inspect</button>
          <a class="btn btn-sm" href="/api/diffs/${d.id}/export/">HTML</a>
        </td>
      </tr>`).join("") || `<tr><td colspan="5" class="empty-state">No differential reports yet.</td></tr>`;

    if (!state.selectedDiffId && state.diffs.length > 0) {
      await loadDiff(state.diffs[0].id);
    }
  }

  async function loadDiff(id) {
    state.selectedDiffId = id;
    const d = await api(`/api/diffs/${id}/`);
    $("diff-summary-line").textContent = `${d.label}: ${d.baseline_samples} → ${d.current_samples} (${d.delta_samples >= 0 ? "+" : ""}${d.delta_samples}, ${d.delta_pct >= 0 ? "+" : ""}${d.delta_pct}%)`;
    $("diff-export-link").href = `/api/diffs/${d.id}/export/`;
    $("diff-export-link").style.display = "inline-flex";
    diffFG.setData(d.diff_tree);

    $("diff-regressions-body").innerHTML = (d.regressions || []).slice(0, 20).map((r) => `
      <tr>
        <td class="mono truncate" title="${esc(r.name)}">${esc(r.name)}</td>
        <td>${r.baseline_total}</td>
        <td>${r.current_total}</td>
        <td><span class="badge ${r.delta > 0 ? "b-red" : "b-green"}">${r.delta >= 0 ? "+" : ""}${r.delta} (${r.delta_pct >= 0 ? "+" : ""}${r.delta_pct}%)</span></td>
        <td><span class="badge ${r.status === "new" || r.status === "regression" ? "b-amber" : "b-blue"}">${esc(r.status)}</span></td>
      </tr>`).join("") || `<tr><td colspan="5" class="empty-state">No function deltas found.</td></tr>`;
  }

  async function handleComputeDiff() {
    const baseId = Number($("diff-base-select").value);
    const currId = Number($("diff-curr-select").value);
    if (!baseId || !currId) return toast("Select two snapshots to compare.", "error");
    try {
      const res = await api("/api/diffs/", {
        method: "POST",
        body: JSON.stringify({
          baseline_id: baseId,
          current_id: currId,
          label: $("diff-label").value || undefined,
        }),
      });
      toast("Differential flamegraph compiled!", "success");
      await refreshDiffs();
      await loadDiff(res.id);
      await refreshStatus();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  // ---------------- Event-Loop Blockers ----------------
  async function refreshBlockers() {
    const data = await api("/api/blockers/");
    const tbody = $("blockers-table-body");
    tbody.innerHTML = (data.blockers || []).map((b) => `
      <tr>
        <td><span class="badge ${b.severity === "critical" ? "b-red" : "b-amber"}">${esc(b.severity)}</span></td>
        <td class="mono truncate" style="max-width:220px" title="${esc(b.coroutine_name)}">${esc(b.coroutine_name)}</td>
        <td class="mono truncate" style="max-width:260px" title="${esc(b.blocking_function)}">${esc(b.blocking_function)}</td>
        <td><b>${Number(b.duration_ms).toFixed(1)} ms</b> <span style="color:var(--muted);font-size:11px">(>${b.threshold_ms}ms)</span></td>
        <td><span class="badge b-blue">${esc(b.detector)}</span></td>
      </tr>`).join("") || `<tr><td colspan="5" class="empty-state">No event-loop blockers recorded yet. Run the <b>sys.monitoring Probe</b> above!</td></tr>`;
  }

  async function runBlockerProbe(probeType = "all") {
    const btn = $("btn-run-probe");
    btn.disabled = true;
    btn.textContent = "Running sys.monitoring Probe...";
    try {
      const threshold = Number($("blocker-threshold-input").value || 20);
      const res = await api("/api/blockers/run-probe/", {
        method: "POST",
        body: JSON.stringify({ threshold_ms: threshold, probe_type: probeType }),
      });
      toast(`PEP 669 sys.monitoring detected ${res.count} blocking frame(s) in ${res.elapsed_ms}ms!`, "success");
      await refreshBlockers();
      await refreshStatus();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Run sys.monitoring Probe";
    }
  }

  // ---------------- Hung-Process Snapshots ----------------
  async function refreshHungSnapshots() {
    const data = await api("/api/hung-snapshots/");
    const wrap = $("hung-list");
    if (!data.hung_snapshots.length) {
      wrap.innerHTML = `<div class="empty-state">No hung-process dumps yet. Trigger a manual dump or enable Hang Mode on the simulator and run the Health Watchdog.</div>`;
      return;
    }
    wrap.innerHTML = data.hung_snapshots.map((h) => `
      <div class="card" style="background:var(--bg-elev);margin-bottom:12px">
        <div class="card-header">
          <div>
            <span class="badge ${h.trigger === "watchdog_timeout" ? "b-red" : "b-blue"}">${esc(h.trigger)}</span>
            <b class="mono" style="margin-left:8px">PID ${h.pid || "N/A"}</b>
            <span style="color:var(--muted);margin-left:8px;font-size:12px">${esc(h.error_reason)}</span>
          </div>
          <span class="mono" style="color:var(--muted);font-size:11px">${new Date(h.created_at).toLocaleString()}</span>
        </div>
        <pre class="trace">${esc(h.raw_dump)}</pre>
      </div>`).join("");
  }

  async function triggerHungDump(pidOverride) {
    const pid = pidOverride || Number($("hung-pid").value);
    if (!pid) return toast("Enter a target PID first.", "error");
    try {
      await api("/api/hung-snapshots/dump/", { method: "POST", body: JSON.stringify({ pid }) });
      toast(`One-shot stack dump captured for PID ${pid}`, "success");
      await refreshHungSnapshots();
      await refreshStatus();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function runWatchdogCheck() {
    const btn = $("btn-watchdog-check");
    btn.disabled = true;
    try {
      const res = await api("/api/hung-snapshots/check/", {
        method: "POST",
        body: JSON.stringify({ timeout_s: Number($("watchdog-timeout").value || 1.2) }),
      });
      if (res.dumped) {
        toast(`Health check timed out! Auto-captured HungSnapshot #${res.snapshot_id}.`, "error");
      } else {
        toast(`Target healthy (${res.response_time_ms} ms). No dump needed.`, "success");
      }
      await refreshHungSnapshots();
      await refreshStatus();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  // ---------------- Overhead Audit Benchmarks ----------------
  async function refreshBenchmarks() {
    const data = await api("/api/benchmarks/");
    const tbody = $("benchmarks-table-body");
    tbody.innerHTML = (data.benchmarks || []).map((b) => `
      <tr>
        <td class="mono truncate" style="max-width:210px">${esc(b.target_url)}</td>
        <td><b>${b.baseline_rps}</b> RPS</td>
        <td><b>${b.profiled_rps}</b> RPS</td>
        <td><span class="badge ${b.passed_under_2pct ? "b-green" : "b-amber"}">${b.overhead_pct}% ${b.passed_under_2pct ? "PASS <2%" : "CHECK"}</span></td>
        <td class="mono">${b.baseline_p99_ms}ms &rarr; ${b.profiled_p99_ms}ms</td>
        <td style="font-size:11px;color:var(--muted)">${esc(b.notes)}</td>
      </tr>`).join("") || `<tr><td colspan="6" class="empty-state">No benchmarks run yet. Start the FastAPI Simulator and run the Overhead Audit!</td></tr>`;

    if (data.benchmarks && data.benchmarks.length) {
      const latest = data.benchmarks[0];
      const maxRps = Math.max(latest.baseline_rps, latest.profiled_rps, 1);
      $("bench-bars").innerHTML = `
        <div class="bar-row">
          <div class="bar-meta"><span>Baseline (No Profiler)</span><b>${latest.baseline_rps} RPS (p99 ${latest.baseline_p99_ms}ms)</b></div>
          <div class="bar-track"><div class="bar-fill" style="width:${(latest.baseline_rps / maxRps) * 100}%;background:var(--accent)"></div></div>
        </div>
        <div class="bar-row">
          <div class="bar-meta"><span>With TachyonPulse Attached (${latest.sampling_rate})</span><b>${latest.profiled_rps} RPS (p99 ${latest.profiled_p99_ms}ms)</b></div>
          <div class="bar-track"><div class="bar-fill" style="width:${(latest.profiled_rps / maxRps) * 100}%;background:${latest.passed_under_2pct ? "var(--green)" : "var(--amber)"}"></div></div>
        </div>`;
    }
  }

  async function runBenchmark() {
    const btn = $("btn-run-bench");
    btn.disabled = true;
    btn.textContent = "Benchmarking...";
    try {
      const res = await api("/api/benchmarks/run/", {
        method: "POST",
        body: JSON.stringify({
          target_url: $("bench-url").value,
          duration_s: Number($("bench-duration").value || 2.5),
          concurrency: Number($("bench-concurrency").value || 8),
          sampling_rate: $("bench-rate").value || "1khz",
        }),
      });
      toast(`Overhead Audit complete: ${res.overhead_pct}% (${res.passed_under_2pct ? "PASS <2%" : "CHECK"})`, res.passed_under_2pct ? "success" : "info");
      await refreshBenchmarks();
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Run Overhead Audit";
    }
  }

  // ---------------- Live WebSocket Stream (2s interval) ----------------
  function startLiveStream() {
    stopLiveStream();
    const pid = $("live-pid").value.trim();
    const mode = $("live-mode").value;
    const rate = $("live-rate").value;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${location.host}/ws/live/?pid=${encodeURIComponent(pid)}&mode=${encodeURIComponent(mode)}&rate=${encodeURIComponent(rate)}`;

    $("live-conn-badge").className = "badge b-amber";
    $("live-conn-badge").textContent = "CONNECTING…";
    $("btn-live-start").disabled = true;
    $("btn-live-stop").disabled = false;

    try {
      const ws = new WebSocket(wsUrl);
      state.ws = ws;
      ws.onopen = () => {
        $("live-conn-badge").className = "badge b-green";
        $("live-conn-badge").textContent = "LIVE (WS 2s)";
        $("badge-live").style.display = "inline-block";
      };
      ws.onmessage = (evt) => {
        const msg = JSON.parse(evt.data);
        renderLiveFrame(msg);
      };
      ws.onerror = () => {
        ws.close();
        fallbackLivePolling(pid, mode);
      };
      ws.onclose = () => {
        if ($("live-conn-badge").textContent.includes("WS")) {
          $("live-conn-badge").className = "badge b-blue";
          $("live-conn-badge").textContent = "IDLE";
          $("badge-live").style.display = "none";
          $("btn-live-start").disabled = false;
          $("btn-live-stop").disabled = true;
        }
      };
    } catch {
      fallbackLivePolling(pid, mode);
    }
  }

  function fallbackLivePolling() {
    $("live-conn-badge").className = "badge b-amber";
    $("live-conn-badge").textContent = "HTTP FALLBACK (2s)";
    $("badge-live").style.display = "inline-block";
    toast("Running HTTP live fallback (start with uvicorn for native WebSockets).", "info");
    const poll = async () => {
      try {
        const data = await api("/api/snapshots/");
        if (data.snapshots && data.snapshots.length) {
          const fg = await api(`/api/snapshots/${data.snapshots[0].id}/flamegraph/`);
          state.liveTicks += 1;
          renderLiveFrame({
            tick: state.liveTicks,
            timestamp: new Date().toLocaleTimeString(),
            source: fg.snapshot.source,
            summary: fg.snapshot.summary,
            tree: fg.tree,
          });
        }
      } catch (e) {
        console.error(e);
      }
    };
    poll();
    state.liveTimer = setInterval(poll, 2000);
  }

  function stopLiveStream() {
    if (state.ws) {
      try { state.ws.close(); } catch {}
      state.ws = null;
    }
    if (state.liveTimer) {
      clearInterval(state.liveTimer);
      state.liveTimer = null;
    }
    $("live-conn-badge").className = "badge b-blue";
    $("live-conn-badge").textContent = "IDLE";
    $("badge-live").style.display = "none";
    $("btn-live-start").disabled = false;
    $("btn-live-stop").disabled = true;
  }

  function renderLiveFrame(msg) {
    const s = msg.summary || {};
    $("live-meta").textContent = `Tick #${msg.tick} • ${msg.timestamp} • Source: ${msg.source} • ${s.total_samples || 0} samples • ${s.blocker_count || 0} blocker(s)`;
    liveFG.setData(msg.tree);
    const blks = s.detected_blockers || [];
    $("live-alerts").innerHTML = blks.length
      ? blks.map((b) => `<div style="padding:8px 10px;border-left:3px solid var(--red);background:var(--red-dim);border-radius:6px;margin-bottom:6px;font-size:12px">
          <b>${esc(b.reason)}</b> in <span class="mono">${esc(b.coroutine_name)}</span> — <span class="mono">${esc(b.blocking_function)}</span> (${b.estimated_ms} ms)
        </div>`).join("")
      : `<div style="color:var(--green);font-size:12px">No blocking calls detected on current frame.</div>`;
  }

  // ---------------- Simulator Controls ----------------
  async function simAction(action) {
    try {
      const res = await api(`/api/simulator/${action}/`, { method: "POST" });
      updateSimulatorBadge(res);
      toast(`Simulator ${action === "start" ? "started (PID " + res.pid + ")" : "stopped"}.`, "success");
      await refreshProcesses();
      await refreshStatus();
    } catch (e) {
      toast(e.message, "error");
    }
  }

  async function simTrigger(anomaly) {
    try {
      const res = await api("/api/simulator/trigger/", {
        method: "POST",
        body: JSON.stringify({ anomaly }),
      });
      if (!res.ok) throw new Error(res.error || "Trigger failed");
      toast(`Triggered simulator anomaly: ${anomaly}`, "success");
      const st = await api("/api/simulator/status/");
      updateSimulatorBadge(st);
    } catch (e) {
      toast(e.message, "error");
    }
  }

  // Expose helper handlers for inline row buttons
  window.TP = {
    selectPid(pid) {
      $("attach-pid").value = pid;
      $("live-pid").value = pid;
      $("hung-pid").value = pid;
      document.querySelector('[data-tab="overview"]').click();
      $("attach-pid").focus();
      toast(`Selected PID ${pid} for attachment.`);
    },
    dumpPid(pid) {
      document.querySelector('[data-tab="hung"]').click();
      triggerHungDump(pid);
    },
    loadSnapshot,
    deleteSnapshot,
    loadDiff,
    simTrigger,
  };

  // ---------------- Boot ----------------
  document.addEventListener("DOMContentLoaded", async () => {
    initTabs();
    mainFG = new TachyonFlamegraph("main-flamegraph");
    liveFG = new TachyonFlamegraph("live-flamegraph");
    diffFG = new TachyonFlamegraph("diff-flamegraph", { isDiff: true });

    $("attach-form").addEventListener("submit", handleAttachSubmit);
    $("btn-load-demo").addEventListener("click", createDemoSnapshots);
    $("btn-refresh-procs").addEventListener("click", refreshProcesses);
    $("btn-fg-reset").addEventListener("click", () => mainFG.resetZoom());
    $("fg-search").addEventListener("input", (e) => mainFG.setSearch(e.target.value));
    $("btn-diff-reset").addEventListener("click", () => diffFG.resetZoom());
    $("diff-search").addEventListener("input", (e) => diffFG.setSearch(e.target.value));
    $("btn-compute-diff").addEventListener("click", handleComputeDiff);
    $("btn-run-probe").addEventListener("click", () => runBlockerProbe("all"));
    $("btn-hung-dump").addEventListener("click", () => triggerHungDump());
    $("btn-watchdog-check").addEventListener("click", runWatchdogCheck);
    $("btn-run-bench").addEventListener("click", runBenchmark);
    $("btn-live-start").addEventListener("click", startLiveStream);
    $("btn-live-stop").addEventListener("click", stopLiveStream);
    $("btn-live-reset").addEventListener("click", () => liveFG.resetZoom());
    $("btn-sim-start").addEventListener("click", () => simAction("start"));
    $("btn-sim-stop").addEventListener("click", () => simAction("stop"));
    $("btn-upload-snapshot").addEventListener("click", async () => {
      try {
        const res = await api("/api/snapshots/upload/", {
          method: "POST",
          body: JSON.stringify({
            label: $("upload-label").value || "Uploaded Folded Stacks",
            folded_stacks: $("upload-folded").value,
          }),
        });
        toast("Folded stack snapshot imported!", "success");
        await refreshSnapshots();
        await loadSnapshot(res.id);
      } catch (e) {
        toast(e.message, "error");
      }
    });

    await Promise.all([
      refreshStatus(),
      refreshProcesses(),
      refreshSnapshots(),
      refreshDiffs(),
      refreshBlockers(),
      refreshHungSnapshots(),
      refreshBenchmarks(),
    ]);
  });
})();
