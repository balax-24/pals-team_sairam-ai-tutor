"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface ApprovalItem {
  approval_id: string;
  temporal_workflow_id: string;
  agent_name: string;
  course_id: string;
  trace_id: string;
  confidence_score: number;
  proposal: Record<string, unknown>;
  tool_calls: Record<string, unknown>[];
  status: string;
}

interface PluginItem {
  plugin_slot: string;
  active_plugin_id: string;
  fallback_plugin_id: string;
  circuit_state: string;
  kill_switch_enabled: boolean;
}

export default function ApprovalsPage() {
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [plugins, setPlugins] = useState<PluginItem[]>([]);
  const [msg, setMsg] = useState("");

  async function reload() {
    const [a, p] = await Promise.all([
      apiFetch<{ approvals: ApprovalItem[] }>("/api/v1/agents/approvals"),
      apiFetch<{ plugins: PluginItem[] }>("/api/v1/plugins"),
    ]);
    setApprovals(a.approvals);
    setPlugins(p.plugins);
  }

  useEffect(() => {
    reload().catch((e) => setMsg(String(e)));
  }, []);

  async function decide(id: string, action: "approve" | "reject") {
    setMsg("");
    await apiFetch(`/api/v1/agents/approvals/${id}/${action}`, {
      method: "POST",
      body: JSON.stringify({ reviewer_id: "balaharish_lead", reviewer_notes: `UI ${action}` }),
    });
    setMsg(`Proposal ${id} marked ${action.toUpperCase()}.`);
    await reload();
  }

  async function toggleKillSwitch(slot: string, current: boolean) {
    await apiFetch(`/api/v1/plugins/${slot}`, {
      method: "PATCH",
      body: JSON.stringify({ kill_switch_enabled: !current }),
    });
    await reload();
  }

  return (
    <div className="space-y-6">
      <div>
        <span className="text-xs font-bold uppercase text-[#5E439C]">Temporal HITL &amp; Plugin Governance</span>
        <h2 className="text-2xl font-bold text-[#0F223A]">AI Agent Approval Queue &amp; Kill-Switch Monitor</h2>
      </div>

      {msg && <div className="p-3 rounded bg-[#EBF5F3] border border-[#0F6A6B] text-sm">{msg}</div>}

      <div className="bg-white border border-[#D8D3C8] rounded-lg p-4 space-y-3">
        <h3 className="font-bold text-sm text-[#0F223A]">Plug-and-Play Registry &amp; Deterministic Kill-Switches</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {plugins.map((pl) => (
            <div key={pl.plugin_slot} className="p-3 rounded bg-[#FAF8F4] border border-[#D8D3C8] flex items-center justify-between gap-2">
              <div>
                <div className="font-bold text-[#0F223A]">{pl.plugin_slot}</div>
                <div className="font-mono text-slate-600">
                  active: {pl.active_plugin_id} · circuit: <b>{pl.circuit_state}</b>
                </div>
              </div>
              <button
                onClick={() => toggleKillSwitch(pl.plugin_slot, pl.kill_switch_enabled)}
                className={`px-3 py-1.5 rounded font-semibold ${
                  pl.kill_switch_enabled ? "bg-[#B84A27] text-white" : "bg-[#0F223A] text-white"
                }`}
              >
                {pl.kill_switch_enabled ? "Kill-Switch ON" : "AI Enabled"}
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="space-y-4">
        {approvals.map((a) => (
          <div key={a.approval_id} className="bg-white border border-[#D8D3C8] rounded-lg p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="text-xs font-mono text-[#5E439C] font-bold">{a.temporal_workflow_id}</span>
                <div className="font-bold text-[#0F223A]">
                  Agent: {a.agent_name} · Course: {a.course_id} · Confidence: {a.confidence_score}
                </div>
              </div>
              <span className="px-2.5 py-1 rounded text-xs font-bold bg-[#FBF5E8] text-[#B47B1B] border border-amber-300">
                {a.status}
              </span>
            </div>
            <pre className="p-3 rounded bg-[#FAF8F4] border border-[#D8D3C8] text-xs overflow-x-auto">
              {JSON.stringify(a.proposal, null, 2)}
            </pre>
            {a.status === "PENDING_APPROVAL" && (
              <div className="flex gap-2">
                <button
                  onClick={() => decide(a.approval_id, "approve")}
                  className="px-4 py-1.5 rounded bg-[#1E6B47] text-white text-xs font-semibold"
                >
                  Approve &amp; Commit to DAG
                </button>
                <button
                  onClick={() => decide(a.approval_id, "reject")}
                  className="px-4 py-1.5 rounded bg-[#B84A27] text-white text-xs font-semibold"
                >
                  Reject
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
