// Clean REST API client connecting React directly to the existing Django backend.

async function request(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

export const api = {
  getStatus: () => request("/api/status/"),
  getProcesses: () => request("/api/processes/"),

  // Simulator
  simulatorStatus: () => request("/api/simulator/status/"),
  simulatorStart: () => request("/api/simulator/start/", { method: "POST" }),
  simulatorStop: () => request("/api/simulator/stop/", { method: "POST" }),
  simulatorTrigger: (anomaly) =>
    request("/api/simulator/trigger/", {
      method: "POST",
      body: JSON.stringify({ anomaly }),
    }),

  // Snapshots
  getSnapshots: () => request("/api/snapshots/"),
  getFlamegraph: (id) => request(`/api/snapshots/${id}/flamegraph/`),
  attachProfile: (payload) =>
    request("/api/snapshots/attach/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  createDemoSnapshots: () => request("/api/snapshots/demo/", { method: "POST" }),
  uploadSnapshot: (payload) =>
    request("/api/snapshots/upload/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteSnapshot: (id) => request(`/api/snapshots/${id}/`, { method: "DELETE" }),

  // Differential Flamegraphs
  getDiffs: () => request("/api/diffs/"),
  getDiff: (id) => request(`/api/diffs/${id}/`),
  createDiff: (payload) =>
    request("/api/diffs/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Event-Loop Blockers (sys.monitoring)
  getBlockers: () => request("/api/blockers/"),
  runBlockerProbe: (payload) =>
    request("/api/blockers/run-probe/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Hung-Process Snapshots
  getHungSnapshots: () => request("/api/hung-snapshots/"),
  triggerHungDump: (pid) =>
    request("/api/hung-snapshots/dump/", {
      method: "POST",
      body: JSON.stringify({ pid }),
    }),
  checkHealthWatchdog: (timeout_s) =>
    request("/api/hung-snapshots/check/", {
      method: "POST",
      body: JSON.stringify({ timeout_s }),
    }),

  // Overhead Audit Benchmarks
  getBenchmarks: () => request("/api/benchmarks/"),
  runBenchmark: (payload) =>
    request("/api/benchmarks/run/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
