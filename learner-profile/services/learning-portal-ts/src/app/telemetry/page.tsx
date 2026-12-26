"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface LogRow {
  timestamp: string;
  level: string;
  service: string;
  trace_id: string;
  event_name: string;
  plugin_id: string;
  duration_us: number;
  detail: string;
}

export default function TelemetryPage() {
  const [logs, setLogs] = useState<LogRow[]>([]);
  const [traceFilter, setTraceFilter] = useState("");
  const [replayOut, setReplayOut] = useState("");

  async function loadLogs() {
    const q = traceFilter ? `?trace_id=${encodeURIComponent(traceFilter)}` : "";
    const res = await apiFetch<{ logs: LogRow[] }>(`/api/v1/telemetry/logs${q}`);
    setLogs(res.logs);
  }

  useEffect(() => {
    loadLogs().catch(() => {});
  }, []);

  async function runReplay() {
    const res = await apiFetch("/api/v1/students/STU-2026-042/replay?course_id=CS301_WAD", { method: "POST" });
    setReplayOut(JSON.stringify(res, null, 2));
  }

  return (
    <div className="space-y-5">
      <div>
        <span className="text-xs font-bold uppercase text-[#B84A27]">OpenTelemetry &amp; Temporal Replay</span>
        <h2 className="text-2xl font-bold text-[#0F223A]">5-Minute Root-Cause Telemetry &amp; Replay Console</h2>
      </div>
      <div className="flex flex-wrap gap-3 text-xs">
        <input
          value={traceFilter}
          onChange={(e) => setTraceFilter(e.target.value)}
          placeholder="Filter by X-Trace-ID..."
          className="p-2 border rounded bg-white w-64"
        />
        <button onClick={loadLogs} className="px-4 py-2 rounded bg-[#0F223A] text-white font-semibold">
          Query OTel Logs
        </button>
        <button onClick={runReplay} className="px-4 py-2 rounded bg-[#5E439C] text-white font-semibold">
          Run Deterministic Replay (STU-2026-042)
        </button>
      </div>
      {replayOut && <pre className="p-3 rounded bg-[#0F223A] text-teal-100 text-xs overflow-x-auto max-h-60">{replayOut}</pre>}
      <div className="bg-white border border-[#D8D3C8] rounded-lg overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="bg-[#0F223A] text-white text-left">
            <tr>
              <th className="p-2.5">Timestamp</th>
              <th className="p-2.5">Level</th>
              <th className="p-2.5">Trace ID</th>
              <th className="p-2.5">Event / Plugin</th>
              <th className="p-2.5">Duration</th>
              <th className="p-2.5">Detail</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((l, i) => (
              <tr key={i} className="border-t border-[#D8D3C8]">
                <td className="p-2.5 font-mono">{l.timestamp.slice(11, 19)}</td>
                <td className="p-2.5 font-bold">{l.level}</td>
                <td className="p-2.5 font-mono text-[#0F6A6B]">{l.trace_id}</td>
                <td className="p-2.5 font-mono">{l.event_name} ({l.plugin_id})</td>
                <td className="p-2.5 font-mono">{l.duration_us} µs</td>
                <td className="p-2.5">{l.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
