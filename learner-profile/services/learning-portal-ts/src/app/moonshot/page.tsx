"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import {
  clearOfflineQueue,
  edgePredictMastery,
  enqueueOfflineEvent,
  loadOfflineQueue,
  type OfflineCrdtEvent,
} from "@/lib/edgeEngine";

export default function MoonshotLabPage() {
  const [studentId, setStudentId] = useState("STU-2026-042");
  const [courseId, setCourseId] = useState("CS301_WAD");
  const [tab, setTab] = useState<"causal" | "boed" | "ast" | "twins" | "zkp" | "edge">("causal");

  // Shared outputs
  const [outJson, setOutJson] = useState<string>("");
  const [err, setErr] = useState("");

  // H1 states
  const [doConcept, setDoConcept] = useState("js_form_validation");
  const [doScore, setDoScore] = useState(0.92);
  const [boedObs, setBoedObs] = useState<{ concept_id: string; is_correct: boolean }[]>([]);
  const [boedNext, setBoedNext] = useState<{ question_id: string; concept_id: string; eig_bits: number } | null>(null);

  // H2 AST state
  const [astLang, setAstLang] = useState("php");
  const [astCode, setAstCode] = useState(
    "$stmt = $pdo->prepare('SELECT * FROM students WHERE id = ?');\n$sql = \"SELECT * FROM logs WHERE uid = $_GET[id]\";"
  );

  // H4 ZKP + Edge CRDT state
  const [zkpPassport, setZkpPassport] = useState<Record<string, unknown> | null>(null);
  const [offlineQueue, setOfflineQueue] = useState<OfflineCrdtEvent[]>([]);

  useEffect(() => {
    setOfflineQueue(loadOfflineQueue());
  }, []);

  async function runCall(label: string, fn: () => Promise<unknown>) {
    setErr("");
    try {
      const res = await fn();
      setOutJson(JSON.stringify({ feature: label, result: res }, null, 2));
    } catch (e) {
      setErr(String(e));
    }
  }

  return (
    <div className="space-y-5">
      <div className="bg-[#0F223A] text-white rounded-lg p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <span className="text-xs font-mono uppercase text-teal-300">Horizons 1 – 4 Deep-Tech Sandbox</span>
          <h2 className="text-2xl font-bold mt-0.5">Team 1 Moonshot AI &amp; Cognitive Engine Lab</h2>
          <p className="text-xs text-slate-300">
            Causal Counterfactuals · BOED Info-Gain · Hypergraph · Disentangled DKT + Conformal · AST Binder · 10k Twins · ZKP · CLT · DP-FedAvg · Edge CRDT
          </p>
        </div>
        <div className="flex gap-2 text-xs text-[#0F223A]">
          <input value={studentId} onChange={(e) => setStudentId(e.target.value)} className="p-2 rounded font-mono w-36 bg-white" />
          <select value={courseId} onChange={(e) => setCourseId(e.target.value)} className="p-2 rounded bg-white">
            <option value="CS301_WAD">CS301_WAD</option>
            <option value="CS302_RNM">CS302_RNM</option>
          </select>
        </div>
      </div>

      <div className="flex flex-wrap gap-2 text-xs">
        {[
          ["causal", "H1: Causal + Hypergraph"],
          ["boed", "H1: BOED Adaptive Probe"],
          ["ast", "H2: Rust AST + DKT + Conformal"],
          ["twins", "H3: 10k Twins + Self-Heal + Graph-RAG"],
          ["zkp", "H4: ZKP Passport + CLT + DP-FedAvg"],
          ["edge", "H4: 0ms Edge CRDT Offline"],
        ].map(([k, label]) => (
          <button
            key={k}
            onClick={() => setTab(k as typeof tab)}
            className={`px-3 py-1.5 rounded font-semibold ${
              tab === k ? "bg-[#5E439C] text-white" : "bg-white border border-[#D8D3C8] text-[#0F223A]"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {err && <div className="p-3 rounded bg-red-50 border border-red-300 text-red-800 text-xs">{err}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 space-y-4 text-xs">
          {tab === "causal" && (
            <>
              <h3 className="font-bold text-sm text-[#0F223A]">Pearl Causal Counterfactual do(M_k) &amp; Hypergraph</h3>
              <div className="flex flex-wrap gap-2 items-end">
                <label className="block flex-1">
                  <span>Intervention Concept (do)</span>
                  <input value={doConcept} onChange={(e) => setDoConcept(e.target.value)} className="mt-1 w-full p-2 border rounded font-mono" />
                </label>
                <label className="block w-24">
                  <span>do Mastery</span>
                  <input type="number" step="0.05" value={doScore} onChange={(e) => setDoScore(Number(e.target.value))} className="mt-1 w-full p-2 border rounded" />
                </label>
                <button
                  onClick={() =>
                    runCall("Causal-PA-BKT Counterfactual", () =>
                      apiFetch(`/api/v1/students/${studentId}/causal-counterfactual`, {
                        method: "POST",
                        body: JSON.stringify({ course_id: courseId, do_concept_id: doConcept, do_mastery: doScore }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#0F223A] text-white font-semibold"
                >
                  Run do-Intervention
                </button>
              </div>
              <div className="pt-2 border-t flex gap-2">
                <button
                  onClick={() =>
                    runCall("Hypergraph Preview (CS301 -> CS302)", () =>
                      apiFetch("/api/v1/hypergraph/transfer", {
                        method: "POST",
                        body: JSON.stringify({ student_id: studentId, apply_transfer: false }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#0F6A6B] text-white font-semibold"
                >
                  Preview CS301 ⇄ CS302 Hypergraph Transfer
                </button>
                <button
                  onClick={() =>
                    runCall("Hypergraph Apply Transfer", () =>
                      apiFetch("/api/v1/hypergraph/transfer", {
                        method: "POST",
                        body: JSON.stringify({ student_id: studentId, apply_transfer: true }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#B47B1B] text-white font-semibold"
                >
                  Apply Warm Priors
                </button>
              </div>
            </>
          )}

          {tab === "boed" && (
            <>
              <h3 className="font-bold text-sm text-[#0F223A]">Bayesian Optimal Experimental Design (EIG Prober)</h3>
              <button
                onClick={() =>
                  runCall("BOED Next Info-Gain Probe", async () => {
                    const res = await apiFetch<{ recommended_next: { question_id: string; concept_id: string; eig_bits: number } | null }>(
                      `/api/v1/students/${studentId}/adaptive-diagnostic/next`,
                      { method: "POST", body: JSON.stringify({ course_id: courseId, observations: boedObs }) }
                    );
                    setBoedNext(res.recommended_next);
                    return res;
                  })
                }
                className="px-3 py-2 rounded bg-[#0F223A] text-white font-semibold"
              >
                Compute Max-EIG Probe (obs={boedObs.length})
              </button>
              {boedNext && (
                <div className="p-3 rounded bg-[#FAF8F4] border border-[#D8D3C8] space-y-2">
                  <div className="font-bold">
                    Recommended Probe: <span className="font-mono text-[#0F6A6B]">{boedNext.concept_id}</span> (EIG={boedNext.eig_bits} bits)
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => setBoedObs([...boedObs, { concept_id: boedNext.concept_id, is_correct: true }])}
                      className="px-3 py-1 rounded bg-[#1E6B47] text-white font-semibold"
                    >
                      Simulate Pass
                    </button>
                    <button
                      onClick={() => setBoedObs([...boedObs, { concept_id: boedNext.concept_id, is_correct: false }])}
                      className="px-3 py-1 rounded bg-[#B84A27] text-white font-semibold"
                    >
                      Simulate Fail
                    </button>
                    <button onClick={() => setBoedObs([])} className="px-3 py-1 rounded border">
                      Reset
                    </button>
                  </div>
                </div>
              )}
            </>
          )}

          {tab === "ast" && (
            <>
              <h3 className="font-bold text-sm text-[#0F223A]">Rust AST Code Binder + Disentangled DKT + Conformal [L, U]</h3>
              <select value={astLang} onChange={(e) => setAstLang(e.target.value)} className="p-2 border rounded bg-white">
                <option value="php">PHP / SQL</option>
                <option value="tsx">React / TSX</option>
                <option value="javascript">JavaScript</option>
                <option value="html">HTML</option>
              </select>
              <textarea value={astCode} onChange={(e) => setAstCode(e.target.value)} rows={4} className="w-full p-2 border rounded font-mono" />
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() =>
                    runCall("Rust AST Structural Analysis", () =>
                      apiFetch("/api/v1/events/code-submission", {
                        method: "POST",
                        body: JSON.stringify({ student_id: studentId, course_id: courseId, language: astLang, code: astCode, commit_as_event: false }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#0F223A] text-white font-semibold"
                >
                  Analyze Code AST
                </button>
                <button
                  onClick={() =>
                    runCall("Disentangled DKT Inference", () =>
                      apiFetch(`/api/v1/students/${studentId}/dkt-disentangle`, {
                        method: "POST",
                        body: JSON.stringify({ course_id: courseId, target_concept_id: doConcept, observed_score: 0.85 }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#5E439C] text-white font-semibold"
                >
                  Run Disentangled DKT
                </button>
                <button
                  onClick={() =>
                    runCall("90% Conformal Mastery Bounds", () =>
                      apiFetch(`/api/v1/students/${studentId}/conformal-bounds?course_id=${courseId}`)
                    )
                  }
                  className="px-3 py-2 rounded bg-[#0F6A6B] text-white font-semibold"
                >
                  Get Conformal [L, U]
                </button>
              </div>
            </>
          )}

          {tab === "twins" && (
            <>
              <h3 className="font-bold text-sm text-[#0F223A]">10,000-Twin Rust Rayon Simulator · Self-Healing · Graph-RAG</h3>
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() =>
                    runCall("10,000-Twin Semester Stress-Test", () =>
                      apiFetch(`/api/v1/courses/${courseId}/twin-stress-test`, {
                        method: "POST",
                        body: JSON.stringify({ num_twins: 10000, weeks: 16, daily_time_minutes: 45 }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#0F223A] text-white font-semibold"
                >
                  Run 10,000 Twins (16w)
                </button>
                <button
                  onClick={() =>
                    runCall("Temporal Self-Healing Curriculum Audit", () =>
                      apiFetch(`/api/v1/courses/${courseId}/self-heal/audit?stage_hitl=false`, { method: "POST" })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#B84A27] text-white font-semibold"
                >
                  Run Self-Heal Audit
                </button>
                <button
                  onClick={() =>
                    runCall("Token-Budgeted Graph-RAG Context", () =>
                      apiFetch(`/api/v1/students/${studentId}/graph-rag-context`, {
                        method: "POST",
                        body: JSON.stringify({ course_id: courseId, query_text: "async fetch javascript sql security", max_tokens: 600 }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#0F6A6B] text-white font-semibold"
                >
                  Run Graph-RAG
                </button>
                <button
                  onClick={() =>
                    runCall("AI Moonshot Coach", () =>
                      apiFetch("/agents/moonshot-coach", {
                        method: "POST",
                        body: JSON.stringify({ student_id: studentId, course_id: courseId }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#5E439C] text-white font-semibold"
                >
                  Run Moonshot Coach
                </button>
              </div>
            </>
          )}

          {tab === "zkp" && (
            <>
              <h3 className="font-bold text-sm text-[#0F223A]">ZKP Skill Passport · CLT Fatigue Filter · DP-Federated</h3>
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() =>
                    runCall("Generate & Verify ZKP Skill Passport", async () => {
                      const p = await apiFetch<Record<string, unknown>>(`/api/v1/students/${studentId}/zkp-passport`, {
                        method: "POST",
                        body: JSON.stringify({ course_id: courseId, threshold: 0.60, min_events: 0 }),
                      });
                      setZkpPassport(p);
                      const v = await apiFetch("/api/v1/zkp/verify", { method: "POST", body: JSON.stringify(p) });
                      return { passport: p, verify_check: v };
                    })
                  }
                  className="px-3 py-2 rounded bg-[#0F223A] text-white font-semibold"
                >
                  Issue + Verify ZKP Passport
                </button>
                <button
                  onClick={() =>
                    runCall("CLT Kalman Cognitive Load", () =>
                      apiFetch(`/api/v1/students/${studentId}/cognitive-load`, {
                        method: "POST",
                        body: JSON.stringify({
                          prev_cognitive_load: 0.42,
                          local_hour_ist: 21,
                          signals: [{ response_time_sec: 72, expected_time_sec: 30, hint_requests: 2, retry_count: 1, is_correct: false }],
                        }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#B47B1B] text-white font-semibold"
                >
                  Estimate Cognitive Load
                </button>
                <button
                  onClick={() =>
                    runCall("DP-Federated Cross-Campus Priors", () =>
                      apiFetch("/api/v1/federated/contribute", {
                        method: "POST",
                        body: JSON.stringify({
                          campus_id: "KCG_SIMULATED_ENCLAVE",
                          concept_deltas: { js_async_fetch: 0.04, mysql_prepared_queries: 0.05 },
                          sample_count: 28,
                          epsilon: 1.2,
                        }),
                      })
                    )
                  }
                  className="px-3 py-2 rounded bg-[#0F6A6B] text-white font-semibold"
                >
                  Submit DP-FedAvg Round
                </button>
              </div>
              {zkpPassport && <div className="text-[11px] font-mono text-[#1E6B47]">Cached Passport Merkle Root ready.</div>}
            </>
          )}

          {tab === "edge" && (
            <>
              <h3 className="font-bold text-sm text-[#0F223A]">0ms Browser Edge PA-BKT &amp; Offline CRDT Sync Queue</h3>
              <p className="text-slate-600">
                Local browser predicted mastery step (0ms network): 0.45 → <b>{edgePredictMastery(0.45, 0.90)}</b>
              </p>
              <div className="flex flex-wrap gap-2">
                <button
                  onClick={() => {
                    const ev: OfflineCrdtEvent = {
                      idempotency_key: `crdt_${Date.now()}`,
                      student_id: studentId,
                      course_id: courseId,
                      source_team: "PORTAL_UI",
                      event_type: "OFFLINE_EDGE_PRACTICE",
                      modality: "quiz",
                      occurred_at: new Date().toISOString(),
                      normalized_score: 0.88,
                      concept_attributions: [{ concept_id: doConcept, weight: 1.0 }],
                      evidence: { edge_offline: true },
                    };
                    setOfflineQueue(enqueueOfflineEvent(ev));
                  }}
                  className="px-3 py-2 rounded bg-[#0F223A] text-white font-semibold"
                >
                  Queue Offline Event ({offlineQueue.length})
                </button>
                <button
                  onClick={() =>
                    runCall("CRDT Batch Sync to Redpanda/Postgres", async () => {
                      const res = await apiFetch("/api/v1/events/crdt-sync", {
                        method: "POST",
                        body: JSON.stringify({ events: offlineQueue }),
                      });
                      clearOfflineQueue();
                      setOfflineQueue([]);
                      return res;
                    })
                  }
                  disabled={offlineQueue.length === 0}
                  className="px-3 py-2 rounded bg-[#1E6B47] text-white font-semibold disabled:opacity-40"
                >
                  Flush CRDT Sync
                </button>
              </div>
            </>
          )}
        </div>

        <div className="bg-[#0F223A] text-teal-100 rounded-lg p-4 overflow-auto max-h-[520px]">
          <div className="text-[11px] font-mono uppercase text-teal-400 mb-2">Live Telemetry &amp; Response Inspector</div>
          <pre className="text-xs font-mono whitespace-pre-wrap">
            {outJson || "// Click any Moonshot action on the left to inspect live sub-millisecond output."}
          </pre>
        </div>
      </div>
    </div>
  );
}
