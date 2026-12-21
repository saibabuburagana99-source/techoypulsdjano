import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import D3FlameGraph from "./components/D3FlameGraph.jsx";

const TABS = [
  { id: "overview", label: "Overview & d3-flame-graph" },
  { id: "live", label: "Live Stream (WS 2s)" },
  { id: "diff", label: "Differential Analysis" },
  { id: "blockers", label: "Event-Loop Blockers" },
  { id: "hung", label: "Hung Snapshots" },
  { id: "benchmark", label: "Overhead Audit (<2%)" },
  { id: "simulator", label: "Target Simulator" },
];

export default function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [toasts, setToasts] = useState([]);

  // Environment / status
  const [status, setStatus] = useState(null);
  const [processes, setProcesses] = useState([]);

  // Snapshots & main flamegraph
  const [snapshots, setSnapshots] = useState([]);
  const [selectedSnapId, setSelectedSnapId] = useState(null);
  const [activeSnapData, setActiveSnapData] = useState(null);
  const [mainSearch, setMainSearch] = useState("");
  const [mainReset, setMainReset] = useState(0);

  // Attach form
  const [attachForm, setAttachForm] = useState({
    pid: "",
    label: "",
    sampling_rate: "1khz",
    duration_s: 3,
    mode: "wall",
    async_mode: "running",
    commit_tag: "",
    async_aware: true,
    all_threads: false,
    native: false,
  });
  const [attaching, setAttaching] = useState(false);

  // Upload folded stacks
  const [uploadLabel, setUploadLabel] = useState("");
  const [uploadFolded, setUploadFolded] = useState("");

  // Live stream (WebSocket 2s)
  const [livePid, setLivePid] = useState("");
  const [liveMode, setLiveMode] = useState("auto");
  const [liveRate, setLiveRate] = useState("1khz");
  const [liveState, setLiveState] = useState("IDLE");
  const [liveFrame, setLiveFrame] = useState(null);
  const [liveReset, setLiveReset] = useState(0);
  const wsRef = useRef(null);
  const pollRef = useRef(null);
  const liveTickRef = useRef(0);

  // Differential analysis
  const [diffs, setDiffs] = useState([]);
  const [diffBaseId, setDiffBaseId] = useState("");
  const [diffCurrId, setDiffCurrId] = useState("");
  const [diffLabel, setDiffLabel] = useState("");
  const [activeDiff, setActiveDiff] = useState(null);
  const [diffSearch, setDiffSearch] = useState("");
  const [diffReset, setDiffReset] = useState(0);

  // Event-loop blockers (sys.monitoring)
  const [blockers, setBlockers] = useState([]);
  const [blockerThreshold, setBlockerThreshold] = useState(20);
  const [probing, setProbing] = useState(false);

  // Hung snapshots
  const [hungSnapshots, setHungSnapshots] = useState([]);
  const [hungPid, setHungPid] = useState("");
  const [watchdogTimeout, setWatchdogTimeout] = useState(1.2);
  const [checkingWatchdog, setCheckingWatchdog] = useState(false);

  // Overhead audit benchmarks
  const [benchmarks, setBenchmarks] = useState([]);
  const [benchUrl, setBenchUrl] = useState("http://127.0.0.1:8090/api/fast");
  const [benchDuration, setBenchDuration] = useState(2.5);
  const [benchConcurrency, setBenchConcurrency] = useState(8);
  const [benchRate, setBenchRate] = useState("1khz");
  const [benchmarking, setBenchmarking] = useState(false);

  const toast = useCallback((msg, kind = "info") => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, msg, kind }]);
    setTimeout(() => setToasts((prev) => prev.filter((t) => t.id !== id)), 4200);
  }, []);

  const refreshStatus = useCallback(async () => {
    const s = await api.getStatus();
    setStatus(s);
    if (s?.simulator?.running && s.simulator.pid) {
      const pidStr = String(s.simulator.pid);
      setAttachForm((f) => (f.pid ? f : { ...f, pid: pidStr }));
      setLivePid((p) => p || pidStr);
      setHungPid((p) => p || pidStr);
    }
    return s;
  }, []);

  const refreshProcesses = useCallback(async () => {
    const data = await api.getProcesses();
    setProcesses(data.processes || []);
  }, []);

  const loadSnapshot = useCallback(
    async (id) => {
      try {
        setSelectedSnapId(id);
        const data = await api.getFlamegraph(id);
        setActiveSnapData(data);
      } catch (e) {
        toast("Failed to load flamegraph: " + e.message, "error");
      }
    },
    [toast]
  );

  const refreshSnapshots = useCallback(async () => {
    const data = await api.getSnapshots();
    const list = data.snapshots || [];
    setSnapshots(list);
    if (list.length >= 2) {
      setDiffBaseId((prev) => prev || String(list[1].id));
      setDiffCurrId((prev) => prev || String(list[0].id));
    } else if (list.length === 1) {
      setDiffBaseId((prev) => prev || String(list[0].id));
      setDiffCurrId((prev) => prev || String(list[0].id));
    }
    return list;
  }, []);

  const loadDiff = useCallback(
    async (id) => {
      try {
        const d = await api.getDiff(id);
        setActiveDiff(d);
      } catch (e) {
        toast("Failed to load diff: " + e.message, "error");
      }
    },
    [toast]
  );

  const refreshDiffs = useCallback(async () => {
    const data = await api.getDiffs();
    const list = data.diffs || [];
    setDiffs(list);
    return list;
  }, []);

  const refreshBlockers = useCallback(async () => {
    const data = await api.getBlockers();
    setBlockers(data.blockers || []);
  }, []);

  const refreshHung = useCallback(async () => {
    const data = await api.getHungSnapshots();
    setHungSnapshots(data.hung_snapshots || []);
  }, []);

  const refreshBenchmarks = useCallback(async () => {
    const data = await api.getBenchmarks();
    setBenchmarks(data.benchmarks || []);
  }, []);

  useEffect(() => {
    (async () => {
      try {
        const [, , snapList, diffList] = await Promise.all([
          refreshStatus(),
          refreshProcesses(),
          refreshSnapshots(),
          refreshDiffs(),
          refreshBlockers(),
          refreshHung(),
          refreshBenchmarks(),
        ]);
        if (snapList.length > 0) await loadSnapshot(snapList[0].id);
        if (diffList.length > 0) await loadDiff(diffList[0].id);
      } catch (e) {
        toast("Could not reach Django backend on /api. Is uvicorn/runserver running?", "error");
      }
    })();

    return () => {
      if (wsRef.current) wsRef.current.close();
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [refreshStatus, refreshProcesses, refreshSnapshots, refreshDiffs, refreshBlockers, refreshHung, refreshBenchmarks, loadSnapshot, loadDiff, toast]);

  // Actions
  const handleAttachSubmit = async (e) => {
    e.preventDefault();
    setAttaching(true);
    try {
      const snap = await api.attachProfile({
        ...attachForm,
        pid: Number(attachForm.pid),
        duration_s: Number(attachForm.duration_s),
      });
      toast(`Captured ${snap.total_samples} samples from PID ${snap.pid}!`, "success");
      await Promise.all([refreshSnapshots(), refreshBlockers(), refreshStatus()]);
      await loadSnapshot(snap.id);
    } catch (err) {
      toast("Attach failed: " + err.message, "error");
    } finally {
      setAttaching(false);
    }
  };

  const handleLoadDemo = async () => {
    try {
      const res = await api.createDemoSnapshots();
      toast("Loaded Commit A (Baseline) vs Commit B (Regression) demo!", "success");
      await Promise.all([refreshSnapshots(), refreshDiffs(), refreshBlockers(), refreshStatus()]);
      await loadSnapshot(res.current.id);
      await loadDiff(res.diff_id);
      setDiffBaseId(String(res.baseline.id));
      setDiffCurrId(String(res.current.id));
    } catch (err) {
      toast(err.message, "error");
    }
  };

  const handleDeleteSnapshot = async (id) => {
    try {
      await api.deleteSnapshot(id);
      if (selectedSnapId === id) {
        setSelectedSnapId(null);
        setActiveSnapData(null);
      }
      toast("Snapshot deleted.", "success");
      await Promise.all([refreshSnapshots(), refreshStatus()]);
    } catch (err) {
      toast(err.message, "error");
    }
  };

  const handleUploadSnapshot = async () => {
    try {
      const snap = await api.uploadSnapshot({
        label: uploadLabel || "Uploaded Folded Profile",
        folded_stacks: uploadFolded,
      });
      toast("Folded stack snapshot imported!", "success");
      setUploadLabel("");
      setUploadFolded("");
      await Promise.all([refreshSnapshots(), refreshStatus()]);
      await loadSnapshot(snap.id);
    } catch (err) {
      toast(err.message, "error");
    }
  };

  const handleComputeDiff = async () => {
    if (!diffBaseId || !diffCurrId) return toast("Select two snapshots to compare.", "error");
    try {
      const res = await api.createDiff({
        baseline_id: Number(diffBaseId),
        current_id: Number(diffCurrId),
        label: diffLabel || undefined,
      });
      toast("Differential flamegraph compiled!", "success");
      await Promise.all([refreshDiffs(), refreshStatus()]);
      await loadDiff(res.id);
    } catch (err) {
      toast(err.message, "error");
    }
  };

  const handleRunProbe = async () => {
    setProbing(true);
    try {
      const res = await api.runBlockerProbe({
        threshold_ms: Number(blockerThreshold || 20),
        probe_type: "all",
      });
      toast(`PEP 669 sys.monitoring detected ${res.count} blocker(s) in ${res.elapsed_ms}ms!`, "success");
      await Promise.all([refreshBlockers(), refreshStatus()]);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setProbing(false);
    }
  };

  const handleHungDump = async (pidOverride) => {
    const pid = pidOverride || Number(hungPid);
    if (!pid) return toast("Enter a target PID first.", "error");
    try {
      await api.triggerHungDump(pid);
      toast(`One-shot stack dump captured for PID ${pid}`, "success");
      await Promise.all([refreshHung(), refreshStatus()]);
    } catch (err) {
      toast(err.message, "error");
    }
  };

  const handleWatchdogCheck = async () => {
    setCheckingWatchdog(true);
    try {
      const res = await api.checkHealthWatchdog(Number(watchdogTimeout || 1.2));
      if (res.dumped) {
        toast(`Health check timed out! Auto-captured HungSnapshot #${res.snapshot_id}.`, "error");
      } else {
        toast(`Target healthy (${res.response_time_ms} ms). No dump needed.`, "success");
      }
      await Promise.all([refreshHung(), refreshStatus()]);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setCheckingWatchdog(false);
    }
  };

  const handleRunBenchmark = async () => {
    setBenchmarking(true);
    try {
      const res = await api.runBenchmark({
        target_url: benchUrl,
        duration_s: Number(benchDuration || 2.5),
        concurrency: Number(benchConcurrency || 8),
        sampling_rate: benchRate,
      });
      toast(
        `Overhead Audit complete: ${res.overhead_pct}% (${res.passed_under_2pct ? "PASS <2%" : "CHECK"})`,
        res.passed_under_2pct ? "success" : "info"
      );
      await refreshBenchmarks();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      setBenchmarking(false);
    }
  };

  const handleSimAction = async (action) => {
    try {
      const res = action === "start" ? await api.simulatorStart() : await api.simulatorStop();
      toast(
        action === "start" ? `Simulator started (PID ${res.pid})` : "Simulator stopped.",
        "success"
      );
      await Promise.all([refreshStatus(), refreshProcesses()]);
    } catch (err) {
      toast(err.message, "error");
    }
  };

  const handleSimTrigger = async (anomaly) => {
    try {
      const res = await api.simulatorTrigger(anomaly);
      if (!res.ok) throw new Error(res.error || "Trigger failed");
      toast(`Triggered anomaly: ${anomaly}`, "success");
      await refreshStatus();
    } catch (err) {
      toast(err.message, "error");
    }
  };

  // Live WebSocket Streaming (2s)
  const stopLiveStream = useCallback(() => {
    if (wsRef.current) {
      try { wsRef.current.close(); } catch {}
      wsRef.current = null;
    }
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    setLiveState("IDLE");
  }, []);

  const startLiveFallback = useCallback(() => {
    setLiveState("HTTP FALLBACK (2s)");
    toast("Using HTTP live fallback (start Django with uvicorn for native WebSockets).", "info");
    const poll = async () => {
      try {
        const list = await api.getSnapshots();
        if (list.snapshots?.length) {
          const fg = await api.getFlamegraph(list.snapshots[0].id);
          liveTickRef.current += 1;
          setLiveFrame({
            tick: liveTickRef.current,
            timestamp: new Date().toLocaleTimeString(),
            source: fg.snapshot.source,
            summary: fg.snapshot.summary,
            tree: fg.tree,
          });
        }
      } catch {}
    };
    poll();
    pollRef.current = setInterval(poll, 2000);
  }, [toast]);

  const startLiveStream = () => {
    stopLiveStream();
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${proto}//${window.location.host}/ws/live/?pid=${encodeURIComponent(livePid)}&mode=${encodeURIComponent(liveMode)}&rate=${encodeURIComponent(liveRate)}`;
    setLiveState("CONNECTING");
    let opened = false;
    try {
      const ws = new WebSocket(wsUrl);
      wsRef.current = ws;
      ws.onopen = () => {
        opened = true;
        setLiveState("LIVE (WS 2s)");
      };
      ws.onmessage = (evt) => {
        setLiveFrame(JSON.parse(evt.data));
      };
      ws.onerror = () => {
        ws.close();
        if (!opened) startLiveFallback();
      };
      ws.onclose = () => {
        if (opened) setLiveState("IDLE");
      };
    } catch {
      startLiveFallback();
    }
  };

  const sim = status?.simulator || {};
  const counts = status?.counts || { snapshots: 0, diffs: 0, blockers: 0, hung_snapshots: 0 };
  const latestBench = benchmarks[0];
  const maxRps = latestBench ? Math.max(latestBench.baseline_rps, latestBench.profiled_rps, 1) : 1;
  const activeSnap = activeSnapData?.snapshot;
  const hotspots = activeSnap?.summary?.top_functions || [];

  return (
    <div className="app-shell">
      {/* Sidebar */}
      <aside className="sidebar">
        <div className="logo">
          <div className="logo-mark">T</div>
          <div>
            <div className="logo-title">TachyonPulse</div>
            <div className="logo-sub">
              React + d3-flame-graph &bull; Py {status?.python_version || "3.15"}
            </div>
          </div>
        </div>

        <nav className="nav">
          {TABS.map((t) => (
            <button
              key={t.id}
              className={`nav-btn ${activeTab === t.id ? "active" : ""}`}
              onClick={() => setActiveTab(t.id)}
            >
              <span>{t.label}</span>
              {t.id === "live" && liveState.startsWith("LIVE") && (
                <span className="nav-badge live">LIVE</span>
              )}
              {t.id === "blockers" && (
                <span className="nav-badge danger">{counts.blockers}</span>
              )}
              {t.id === "hung" && (
                <span className="nav-badge">{counts.hung_snapshots}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="status-row">
            <span>
              <span className={`dot ${status?.tachyon_available ? "green" : "amber"}`} />
              Tachyon PEP 799
            </span>
            <span className="mono">{status?.tachyon_available ? "READY" : "OFF"}</span>
          </div>
          <div className="status-row">
            <span>
              <span className={`dot ${status?.sys_monitoring_available ? "green" : "red"}`} />
              sys.monitoring
            </span>
            <span className="mono">{status?.sys_monitoring_available ? "PEP 669" : "N/A"}</span>
          </div>
          <div className="status-row">
            <span>
              <span className={`dot ${sim.running ? (sim.healthy ? "green" : "amber") : "red"}`} />
              Simulator
            </span>
            <span className="mono">{sim.running ? `PID ${sim.pid}` : "—"}</span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="main">
        <div className="topbar">
          <div>
            <h1 className="page-title">Production Async &amp; Thread Profiler</h1>
            <p className="page-sub">
              React + <code>d3-flame-graph</code> dashboard powered by Python 3.15 Tachyon &amp; Django ASGI WebSockets.
            </p>
          </div>
          <div className="topbar-actions">
            <button className="btn btn-amber" onClick={handleLoadDemo}>
              Load Commit A vs B Demo
            </button>
            <button className="btn btn-primary" disabled={Boolean(sim.running)} onClick={() => handleSimAction("start")}>
              Start FastAPI Simulator
            </button>
            <button className="btn btn-danger" disabled={!sim.running} onClick={() => handleSimAction("stop")}>
              Stop Simulator
            </button>
          </div>
        </div>

        {/* KPI Strip */}
        <div className="kpi-grid">
          <div className="card" style={{ margin: 0 }}>
            <div className="kpi-label">Snapshots</div>
            <div className="kpi-value">{counts.snapshots}</div>
            <div className="kpi-foot">Folded &amp; async-aware</div>
          </div>
          <div className="card" style={{ margin: 0 }}>
            <div className="kpi-label">Diff Reports</div>
            <div className="kpi-value">{counts.diffs}</div>
            <div className="kpi-foot">Before / After regressions</div>
          </div>
          <div className="card" style={{ margin: 0 }}>
            <div className="kpi-label">Loop Blockers</div>
            <div className="kpi-value" style={{ color: "var(--red)" }}>{counts.blockers}</div>
            <div className="kpi-foot">Threshold &gt; {status?.defaults?.blocker_threshold_ms ?? 20}ms</div>
          </div>
          <div className="card" style={{ margin: 0 }}>
            <div className="kpi-label">Hung Dumps</div>
            <div className="kpi-value" style={{ color: "var(--amber)" }}>{counts.hung_snapshots}</div>
            <div className="kpi-foot">Post-mortem tracebacks</div>
          </div>
        </div>

        {/* TAB 1: OVERVIEW */}
        {activeTab === "overview" && (
          <>
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Interactive Flamegraph (d3-flame-graph)</h2>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <span className="mono" style={{ color: "var(--muted)", fontSize: 12 }}>
                    {activeSnap
                      ? `${activeSnap.label} — ${activeSnap.total_samples} samples | ${activeSnap.thread_count}T / ${activeSnap.coroutine_count}C`
                      : "Select or capture a snapshot"}
                  </span>
                  {activeSnap && (
                    <a className="btn btn-sm" href={`/api/snapshots/${activeSnap.id}/export/`}>
                      Export HTML
                    </a>
                  )}
                </div>
              </div>
              <div className="fg-toolbar">
                <input
                  className="input"
                  value={mainSearch}
                  onChange={(e) => setMainSearch(e.target.value)}
                  placeholder="Search frame (e.g. json.loads, time.sleep, Task-)..."
                  style={{ maxWidth: 360 }}
                />
                <button className="btn btn-sm" onClick={() => setMainReset((n) => n + 1)}>
                  Reset Zoom
                </button>
              </div>
              <D3FlameGraph
                data={activeSnapData?.tree}
                searchQuery={mainSearch}
                resetSignal={mainReset}
              />
              <div className="fg-legend">
                <span><i className="fg-swatch" style={{ background: "#ef4444" }} />Event-Loop Blocker</span>
                <span><i className="fg-swatch" style={{ background: "#38bdf8" }} />Async / Coroutine</span>
                <span><i className="fg-swatch" style={{ background: "#a78bfa" }} />OS Thread</span>
                <span><i className="fg-swatch" style={{ background: "#34d399" }} />Python Frame</span>
                <span><i className="fg-swatch" style={{ background: "#f59e0b" }} />&lt;GC&gt;</span>
                <span><i className="fg-swatch" style={{ background: "#94a3b8" }} />&lt;native&gt;</span>
              </div>
            </div>

            <div className="two-col">
              <div className="card">
                <div className="card-header"><h2 className="card-title">External PID Attachment (Python 3.15 Tachyon)</h2></div>
                <form onSubmit={handleAttachSubmit}>
                  <div className="form-row">
                    <div className="field">
                      <label>Target PID</label>
                      <input className="input mono" type="number" required value={attachForm.pid} onChange={(e) => setAttachForm({ ...attachForm, pid: e.target.value })} placeholder="e.g. 12345" />
                    </div>
                    <div className="field">
                      <label>Snapshot Label</label>
                      <input className="input" value={attachForm.label} onChange={(e) => setAttachForm({ ...attachForm, label: e.target.value })} placeholder="p99 spike capture" />
                    </div>
                    <div className="field">
                      <label>Sampling Rate</label>
                      <select value={attachForm.sampling_rate} onChange={(e) => setAttachForm({ ...attachForm, sampling_rate: e.target.value })}>
                        <option value="1khz">1khz (Default)</option>
                        <option value="500hz">500hz</option>
                        <option value="2khz">2khz</option>
                        <option value="5khz">5khz</option>
                      </select>
                    </div>
                    <div className="field">
                      <label>Duration (s)</label>
                      <input className="input" type="number" min="1" max="30" step="1" value={attachForm.duration_s} onChange={(e) => setAttachForm({ ...attachForm, duration_s: e.target.value })} />
                    </div>
                  </div>
                  <div className="form-row">
                    <div className="field">
                      <label>Sampling Mode</label>
                      <select value={attachForm.mode} onChange={(e) => setAttachForm({ ...attachForm, mode: e.target.value })}>
                        <option value="wall">wall</option>
                        <option value="cpu">cpu</option>
                        <option value="gil">gil</option>
                        <option value="exception">exception</option>
                      </select>
                    </div>
                    <div className="field">
                      <label>Async Mode</label>
                      <select value={attachForm.async_mode} onChange={(e) => setAttachForm({ ...attachForm, async_mode: e.target.value })}>
                        <option value="running">running</option>
                        <option value="all">all (incl. waiting)</option>
                      </select>
                    </div>
                    <div className="field">
                      <label>Commit Tag</label>
                      <input className="input mono" value={attachForm.commit_tag} onChange={(e) => setAttachForm({ ...attachForm, commit_tag: e.target.value })} placeholder="git sha" />
                    </div>
                  </div>
                  <div className="checks">
                    <label>
                      <input
                        type="checkbox"
                        checked={attachForm.async_aware}
                        onChange={(e) =>
                          setAttachForm({
                            ...attachForm,
                            async_aware: e.target.checked,
                            all_threads: e.target.checked ? false : attachForm.all_threads,
                          })
                        }
                      />
                      --async-aware (task-based)
                    </label>
                    <label>
                      <input
                        type="checkbox"
                        checked={attachForm.all_threads}
                        onChange={(e) =>
                          setAttachForm({
                            ...attachForm,
                            all_threads: e.target.checked,
                            async_aware: e.target.checked ? false : attachForm.async_aware,
                          })
                        }
                      />
                      --all-threads (-a, sync mode)
                    </label>
                    <label>
                      <input
                        type="checkbox"
                        checked={attachForm.native}
                        onChange={(e) => setAttachForm({ ...attachForm, native: e.target.checked })}
                      />
                      --native
                    </label>
                  </div>
                  <button type="submit" className="btn btn-primary" disabled={attaching}>
                    {attaching ? "Sampling PID..." : "Attach & Sample PID"}
                  </button>
                </form>
              </div>

              <div className="card">
                <div className="card-header"><h2 className="card-title">Top Hotspot Functions</h2></div>
                <div className="table-wrap">
                  <table>
                    <thead><tr><th>Function</th><th>Self</th><th>Total</th><th>Kind</th></tr></thead>
                    <tbody>
                      {hotspots.length ? hotspots.slice(0, 12).map((h, i) => (
                        <tr key={i}>
                          <td className="mono truncate" title={h.name}>{h.name}</td>
                          <td>{h.self_samples} ({h.self_pct}%)</td>
                          <td>{h.total_samples} ({h.total_pct}%)</td>
                          <td><span className={`badge ${h.kind === "blocker" ? "b-red" : "b-blue"}`}>{h.kind}</span></td>
                        </tr>
                      )) : <tr><td colSpan={4} className="empty-state">No hotspot rows yet.</td></tr>}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Live Python Processes</h2>
                <button className="btn btn-sm" onClick={refreshProcesses}>Refresh PIDs</button>
              </div>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>PID</th><th>Role</th><th>Threads</th><th>Memory</th><th>Command</th><th>Action</th></tr></thead>
                  <tbody>
                    {processes.length ? processes.map((p) => (
                      <tr key={p.pid}>
                        <td className="mono"><b>{p.pid}</b></td>
                        <td>
                          {p.is_simulator ? <span className="badge b-green">SIMULATOR</span> : p.is_self ? <span className="badge b-purple">BACKEND</span> : <span className="badge b-blue">PY</span>}
                        </td>
                        <td>{p.num_threads}</td>
                        <td>{p.memory_mb} MB</td>
                        <td className="mono truncate" title={p.cmdline}>{p.cmdline}</td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <button className="btn btn-sm btn-primary" style={{ marginRight: 6 }} onClick={() => {
                            setAttachForm((f) => ({ ...f, pid: String(p.pid) }));
                            setLivePid(String(p.pid));
                            setHungPid(String(p.pid));
                            toast(`Selected PID ${p.pid}`);
                          }}>Attach</button>
                          <button className="btn btn-sm" onClick={() => {
                            setActiveTab("hung");
                            handleHungDump(p.pid);
                          }}>Dump</button>
                        </td>
                      </tr>
                    )) : <tr><td colSpan={6} className="empty-state">No Python processes discovered.</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="two-col">
              <div className="card">
                <div className="card-header"><h2 className="card-title">Captured Snapshots</h2></div>
                <div className="table-wrap">
                  <table>
                    <thead><tr><th>Label</th><th>PID</th><th>Samples</th><th>Shape</th><th>Blockers</th><th>Actions</th></tr></thead>
                    <tbody>
                      {snapshots.length ? snapshots.map((s) => (
                        <tr key={s.id} style={s.id === selectedSnapId ? { background: "rgba(56,189,248,0.08)" } : undefined}>
                          <td>
                            <b>{s.label}</b>
                            <div className="mono" style={{ color: "var(--muted)", fontSize: 11 }}>{s.commit_tag || s.source}</div>
                          </td>
                          <td className="mono">{s.pid || "—"}</td>
                          <td><b>{s.total_samples}</b></td>
                          <td>{s.thread_count}T / {s.coroutine_count}C</td>
                          <td><span className={`badge ${s.blocker_count > 0 ? "b-red" : "b-green"}`}>{s.blocker_count}</span></td>
                          <td style={{ whiteSpace: "nowrap" }}>
                            <button className="btn btn-sm btn-primary" style={{ marginRight: 4 }} onClick={() => loadSnapshot(s.id)}>View</button>
                            <a className="btn btn-sm" style={{ marginRight: 4 }} href={`/api/snapshots/${s.id}/export/`}>HTML</a>
                            <button className="btn btn-sm btn-danger" onClick={() => handleDeleteSnapshot(s.id)}>×</button>
                          </td>
                        </tr>
                      )) : <tr><td colSpan={6} className="empty-state">No snapshots yet. Click <b>Load Commit A vs B Demo</b>!</td></tr>}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="card">
                <div className="card-header"><h2 className="card-title">Import Folded Stacks</h2></div>
                <div className="field" style={{ marginBottom: 10 }}>
                  <label>Label</label>
                  <input className="input" value={uploadLabel} onChange={(e) => setUploadLabel(e.target.value)} placeholder="Imported profile" />
                </div>
                <div className="field" style={{ marginBottom: 10 }}>
                  <label>Folded Stack Text (<code>a;b;c 42</code>)</label>
                  <textarea value={uploadFolded} onChange={(e) => setUploadFolded(e.target.value)} placeholder="[thread:MainThread];asyncio.run;route_api;json.loads 120" />
                </div>
                <button className="btn btn-sm btn-primary" onClick={handleUploadSnapshot}>Import Snapshot</button>
              </div>
            </div>
          </>
        )}

        {/* TAB 2: LIVE STREAM */}
        {activeTab === "live" && (
          <>
            <div className="card">
              <div className="card-header">
                <div>
                  <h2 className="card-title">Real-Time WebSocket Flamegraph Stream (Every 2s)</h2>
                  <div className="mono" style={{ color: "var(--muted)", fontSize: 12, marginTop: 4 }}>
                    {liveFrame
                      ? `Tick #${liveFrame.tick} • ${liveFrame.timestamp} • Source: ${liveFrame.source} • ${liveFrame.summary?.total_samples || 0} samples • ${liveFrame.summary?.blocker_count || 0} blocker(s)`
                      : "Stream idle. Click Start Live Stream to begin."}
                  </div>
                </div>
                <span className={`badge ${liveState.startsWith("LIVE") ? "b-green" : liveState.includes("FALLBACK") || liveState === "CONNECTING" ? "b-amber" : "b-blue"}`}>
                  {liveState}
                </span>
              </div>
              <div className="form-row">
                <div className="field"><label>Target PID (optional)</label><input className="input mono" value={livePid} onChange={(e) => setLivePid(e.target.value)} placeholder="Blank = demo stream" /></div>
                <div className="field">
                  <label>Stream Mode</label>
                  <select value={liveMode} onChange={(e) => setLiveMode(e.target.value)}>
                    <option value="auto">auto (attach PID or demo)</option>
                    <option value="attach">attach live PID only</option>
                    <option value="demo">demo live stream</option>
                  </select>
                </div>
                <div className="field">
                  <label>Sampling Rate</label>
                  <select value={liveRate} onChange={(e) => setLiveRate(e.target.value)}>
                    <option value="1khz">1khz</option>
                    <option value="500hz">500hz</option>
                  </select>
                </div>
              </div>
              <div className="fg-toolbar">
                <button className="btn btn-success" onClick={startLiveStream}>Start Live Stream</button>
                <button className="btn btn-danger" disabled={liveState === "IDLE"} onClick={stopLiveStream}>Stop Stream</button>
                <button className="btn btn-sm" onClick={() => setLiveReset((n) => n + 1)}>Reset Zoom</button>
              </div>
              <D3FlameGraph data={liveFrame?.tree} resetSignal={liveReset} />
            </div>

            <div className="card">
              <div className="card-header"><h2 className="card-title">Live Event-Loop Blocker Alerts</h2></div>
              {liveFrame?.summary?.detected_blockers?.length ? (
                liveFrame.summary.detected_blockers.map((b, idx) => (
                  <div key={idx} style={{ padding: "8px 10px", borderLeft: "3px solid var(--red)", background: "var(--red-dim)", borderRadius: 6, marginBottom: 6, fontSize: 12 }}>
                    <b>{b.reason}</b> in <span className="mono">{b.coroutine_name}</span> — <span className="mono">{b.blocking_function}</span> ({b.estimated_ms} ms)
                  </div>
                ))
              ) : (
                <div style={{ color: liveFrame ? "var(--green)" : "var(--muted)", fontSize: 13 }}>
                  {liveFrame ? "No blocking calls detected on current frame." : "Waiting for stream frames..."}
                </div>
              )}
            </div>
          </>
        )}

        {/* TAB 3: DIFFERENTIAL ANALYSIS */}
        {activeTab === "diff" && (
          <>
            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Compare Two Snapshots (Commit A vs Commit B)</h2>
                {activeDiff && <a className="btn btn-sm" href={`/api/diffs/${activeDiff.id}/export/`}>Export Diff HTML</a>}
              </div>
              <div className="form-row">
                <div className="field">
                  <label>Baseline (A)</label>
                  <select value={diffBaseId} onChange={(e) => setDiffBaseId(e.target.value)}>
                    {snapshots.map((s) => <option key={s.id} value={s.id}>#{s.id} - {s.label} ({s.total_samples})</option>)}
                  </select>
                </div>
                <div className="field">
                  <label>Current (B)</label>
                  <select value={diffCurrId} onChange={(e) => setDiffCurrId(e.target.value)}>
                    {snapshots.map((s) => <option key={s.id} value={s.id}>#{s.id} - {s.label} ({s.total_samples})</option>)}
                  </select>
                </div>
                <div className="field">
                  <label>Diff Label</label>
                  <input className="input" value={diffLabel} onChange={(e) => setDiffLabel(e.target.value)} placeholder="Release v1.4 vs v1.5" />
                </div>
              </div>
              <button className="btn btn-primary" onClick={handleComputeDiff}>Compute Differential Flamegraph</button>
            </div>

            <div className="card">
              <div className="card-header">
                <h2 className="card-title">Differential d3-flame-graph</h2>
                <span className="mono" style={{ color: "var(--muted)", fontSize: 12 }}>
                  {activeDiff
                    ? `${activeDiff.label}: ${activeDiff.baseline_samples} → ${activeDiff.current_samples} (${activeDiff.delta_samples >= 0 ? "+" : ""}${activeDiff.delta_samples}, ${activeDiff.delta_pct >= 0 ? "+" : ""}${activeDiff.delta_pct}%)`
                    : "No diff selected."}
                </span>
              </div>
              <div className="fg-toolbar">
                <input className="input" value={diffSearch} onChange={(e) => setDiffSearch(e.target.value)} placeholder="Filter frame..." style={{ maxWidth: 320 }} />
                <button className="btn btn-sm" onClick={() => setDiffReset((n) => n + 1)}>Reset Zoom</button>
              </div>
              <D3FlameGraph data={activeDiff?.diff_tree} isDiff searchQuery={diffSearch} resetSignal={diffReset} />
              <div className="fg-legend">
                <span><i className="fg-swatch" style={{ background: "#ef4444" }} />CPU / Time Regression (+samples)</span>
                <span><i className="fg-swatch" style={{ background: "#38bdf8" }} />Improvement (-samples)</span>
                <span><i className="fg-swatch" style={{ background: "#94a3b8" }} />Unchanged</span>
              </div>
            </div>

            <div className="two-col">
              <div className="card">
                <div className="card-header"><h2 className="card-title">Function Regression Table</h2></div>
                <div className="table-wrap">
                  <table>
                    <thead><tr><th>Function</th><th>Base</th><th>Curr</th><th>Delta</th><th>Status</th></tr></thead>
                    <tbody>
                      {activeDiff?.regressions?.length ? activeDiff.regressions.slice(0, 20).map((r, i) => (
                        <tr key={i}>
                          <td className="mono truncate" title={r.name}>{r.name}</td>
                          <td>{r.baseline_total}</td>
                          <td>{r.current_total}</td>
                          <td><span className={`badge ${r.delta > 0 ? "b-red" : "b-green"}`}>{r.delta >= 0 ? "+" : ""}{r.delta} ({r.delta_pct >= 0 ? "+" : ""}{r.delta_pct}%)</span></td>
                          <td><span className={`badge ${r.status === "new" || r.status === "regression" ? "b-amber" : "b-blue"}`}>{r.status}</span></td>
                        </tr>
                      )) : <tr><td colSpan={5} className="empty-state">No deltas yet.</td></tr>}
                    </tbody>
                  </table>
                </div>
              </div>
              <div className="card">
                <div className="card-header"><h2 className="card-title">Saved Diff Reports</h2></div>
                <div className="table-wrap">
                  <table>
                    <thead><tr><th>Label</th><th>Samples</th><th>Delta</th><th>Actions</th></tr></thead>
                    <tbody>
                      {diffs.length ? diffs.map((d) => (
                        <tr key={d.id}>
                          <td><b>{d.label}</b></td>
                          <td>{d.baseline_samples} → {d.current_samples}</td>
                          <td><span className={`badge ${d.delta_samples > 0 ? "b-red" : "b-green"}`}>{d.delta_samples >= 0 ? "+" : ""}{d.delta_samples}</span></td>
                          <td style={{ whiteSpace: "nowrap" }}>
                            <button className="btn btn-sm btn-primary" style={{ marginRight: 4 }} onClick={() => loadDiff(d.id)}>Inspect</button>
                            <a className="btn btn-sm" href={`/api/diffs/${d.id}/export/`}>HTML</a>
                          </td>
                        </tr>
                      )) : <tr><td colSpan={4} className="empty-state">No saved diffs.</td></tr>}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </>
        )}

        {/* TAB 4: EVENT-LOOP BLOCKERS */}
        {activeTab === "blockers" && (
          <div className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Event-Loop Blocker Detector (<code>sys.monitoring</code> / PEP 669)</h2>
                <p className="page-sub">Identifies coroutines holding the event loop longer than the configurable threshold.</p>
              </div>
            </div>
            <div className="fg-toolbar">
              <label style={{ fontSize: 12, color: "var(--muted)" }}>Threshold (ms):</label>
              <input className="input mono" type="number" value={blockerThreshold} min="5" max="1000" onChange={(e) => setBlockerThreshold(e.target.value)} style={{ width: 90 }} />
              <button className="btn btn-primary" disabled={probing} onClick={handleRunProbe}>
                {probing ? "Running Probe..." : "Run sys.monitoring Probe"}
              </button>
            </div>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Severity</th><th>Coroutine</th><th>Blocking Function</th><th>Duration</th><th>Detector</th></tr></thead>
                <tbody>
                  {blockers.length ? blockers.map((b) => (
                    <tr key={b.id}>
                      <td><span className={`badge ${b.severity === "critical" ? "b-red" : "b-amber"}`}>{b.severity}</span></td>
                      <td className="mono truncate" title={b.coroutine_name}>{b.coroutine_name}</td>
                      <td className="mono truncate" title={b.blocking_function}>{b.blocking_function}</td>
                      <td><b>{Number(b.duration_ms).toFixed(1)} ms</b> <span style={{ color: "var(--muted)", fontSize: 11 }}>( &gt;{b.threshold_ms}ms)</span></td>
                      <td><span className="badge b-blue">{b.detector}</span></td>
                    </tr>
                  )) : <tr><td colSpan={5} className="empty-state">No blockers recorded yet. Click <b>Run sys.monitoring Probe</b>!</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {/* TAB 5: HUNG SNAPSHOTS */}
        {activeTab === "hung" && (
          <>
            <div className="card">
              <div className="card-header"><h2 className="card-title">Hung-Process Watchdog &amp; One-Shot Post-Mortem Dumps</h2></div>
              <div className="form-row">
                <div className="field"><label>Manual Dump PID</label><input className="input mono" type="number" value={hungPid} onChange={(e) => setHungPid(e.target.value)} placeholder="PID" /></div>
                <div className="field"><label>Health Watchdog Timeout (s)</label><input className="input" type="number" step="0.2" value={watchdogTimeout} onChange={(e) => setWatchdogTimeout(e.target.value)} /></div>
              </div>
              <div className="fg-toolbar">
                <button className="btn btn-primary" onClick={() => handleHungDump()}>Capture One-Shot Dump</button>
                <button className="btn btn-amber" disabled={checkingWatchdog} onClick={handleWatchdogCheck}>
                  {checkingWatchdog ? "Checking..." : "Check Simulator Health (Auto-Dump on Timeout)"}
                </button>
              </div>
            </div>
            {hungSnapshots.length ? hungSnapshots.map((h) => (
              <div className="card" key={h.id} style={{ background: "var(--bg-elev)" }}>
                <div className="card-header">
                  <div>
                    <span className={`badge ${h.trigger === "watchdog_timeout" ? "b-red" : "b-blue"}`}>{h.trigger}</span>
                    <b className="mono" style={{ marginLeft: 8 }}>PID {h.pid || "N/A"}</b>
                    <span style={{ color: "var(--muted)", marginLeft: 8, fontSize: 12 }}>{h.error_reason}</span>
                  </div>
                  <span className="mono" style={{ color: "var(--muted)", fontSize: 11 }}>{new Date(h.created_at).toLocaleString()}</span>
                </div>
                <pre className="trace">{h.raw_dump}</pre>
              </div>
            )) : <div className="card empty-state">No hung-process dumps yet.</div>}
          </>
        )}

        {/* TAB 6: OVERHEAD AUDIT */}
        {activeTab === "benchmark" && (
          <>
            <div className="card">
              <div className="card-header"><h2 className="card-title">Overhead Audit Lab (Prove Throughput Degradation &lt; 2%)</h2></div>
              <div className="form-row">
                <div className="field"><label>Target Endpoint URL</label><input className="input mono" value={benchUrl} onChange={(e) => setBenchUrl(e.target.value)} /></div>
                <div className="field"><label>Duration (s)</label><input className="input" type="number" step="0.5" value={benchDuration} onChange={(e) => setBenchDuration(e.target.value)} /></div>
                <div className="field"><label>Concurrency</label><input className="input" type="number" value={benchConcurrency} onChange={(e) => setBenchConcurrency(e.target.value)} /></div>
                <div className="field">
                  <label>Sampling Rate</label>
                  <select value={benchRate} onChange={(e) => setBenchRate(e.target.value)}>
                    <option value="1khz">1khz</option>
                    <option value="500hz">500hz</option>
                  </select>
                </div>
              </div>
              <button className="btn btn-primary" disabled={benchmarking} onClick={handleRunBenchmark}>
                {benchmarking ? "Benchmarking..." : "Run Overhead Audit"}
              </button>
              {latestBench && (
                <div style={{ marginTop: 18 }}>
                  <div className="bar-row">
                    <div className="bar-meta">
                      <span>Baseline (No Profiler)</span>
                      <b>{latestBench.baseline_rps} RPS (p99 {latestBench.baseline_p99_ms}ms)</b>
                    </div>
                    <div className="bar-track">
                      <div className="bar-fill" style={{ width: `${(latestBench.baseline_rps / maxRps) * 100}%`, background: "var(--accent)" }} />
                    </div>
                  </div>
                  <div className="bar-row">
                    <div className="bar-meta">
                      <span>With TachyonPulse Attached ({latestBench.sampling_rate})</span>
                      <b>{latestBench.profiled_rps} RPS (p99 {latestBench.profiled_p99_ms}ms)</b>
                    </div>
                    <div className="bar-track">
                      <div className="bar-fill" style={{ width: `${(latestBench.profiled_rps / maxRps) * 100}%`, background: latestBench.passed_under_2pct ? "var(--green)" : "var(--amber)" }} />
                    </div>
                  </div>
                </div>
              )}
            </div>
            <div className="card">
              <div className="card-header"><h2 className="card-title">Benchmark History</h2></div>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Target</th><th>Baseline</th><th>Profiled</th><th>Overhead</th><th>p99 Latency</th><th>Notes</th></tr></thead>
                  <tbody>
                    {benchmarks.length ? benchmarks.map((b) => (
                      <tr key={b.id}>
                        <td className="mono truncate">{b.target_url}</td>
                        <td><b>{b.baseline_rps}</b> RPS</td>
                        <td><b>{b.profiled_rps}</b> RPS</td>
                        <td><span className={`badge ${b.passed_under_2pct ? "b-green" : "b-amber"}`}>{b.overhead_pct}% {b.passed_under_2pct ? "PASS <2%" : "CHECK"}</span></td>
                        <td className="mono">{b.baseline_p99_ms}ms → {b.profiled_p99_ms}ms</td>
                        <td style={{ fontSize: 11, color: "var(--muted)" }}>{b.notes}</td>
                      </tr>
                    )) : <tr><td colSpan={6} className="empty-state">No benchmarks run yet.</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}

        {/* TAB 7: SIMULATOR */}
        {activeTab === "simulator" && (
          <div className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Chaotic FastAPI + Asyncio Target Workload Simulator</h2>
                <div className="page-sub">
                  Endpoint: <code className="mono">{sim.url || "http://127.0.0.1:8090"}</code> &bull; Status:{" "}
                  <b>{sim.running ? (sim.healthy ? "Running (Healthy)" : "Running (Hung/Busy)") : "Stopped"}</b>
                </div>
              </div>
            </div>
            <p style={{ color: "var(--muted)", marginTop: 0 }}>
              Trigger real bottlenecks in the separate FastAPI target process without modifying its code, then attach TachyonPulse to its PID:
            </p>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <button className="btn btn-danger" onClick={() => handleSimTrigger("blocking-sleep")}>Hidden 60ms time.sleep()</button>
              <button className="btn btn-danger" onClick={() => handleSimTrigger("blocking-json")}>Rogue Sync json.loads()</button>
              <button className="btn btn-amber" onClick={() => handleSimTrigger("cpu-spike")}>CPU Spike Loop</button>
              <button className="btn btn-amber" onClick={() => handleSimTrigger("chaos")}>Full Chaos Mix</button>
              <button className="btn" onClick={() => handleSimTrigger("memory-leak")}>+2MB Memory Leak</button>
              <button className="btn" onClick={() => handleSimTrigger("memory-reset")}>Reset Memory</button>
              <button className="btn btn-danger" onClick={() => handleSimTrigger("hang-on")}>Enable /health Hang (5s)</button>
              <button className="btn btn-success" onClick={() => handleSimTrigger("hang-off")}>Restore /health</button>
            </div>
          </div>
        )}
      </main>

      <div className="toast-container">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>{t.msg}</div>
        ))}
      </div>
    </div>
  );
}
