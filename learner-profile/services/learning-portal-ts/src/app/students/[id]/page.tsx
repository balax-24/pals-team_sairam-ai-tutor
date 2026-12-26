"use client";

import Link from "next/link";
import { Suspense, use, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { apiFetch, barColor, tierColor } from "@/lib/api";

interface MasteryItem {
  concept_id: string;
  name: string;
  mastery: number;
  confidence: number;
  tier: string;
  prereq_readiness: number;
  prereq_blocked: boolean;
  blocking_prereq: string | null;
  self_reported_challenging: boolean;
}

interface ContextBundle {
  trace_id: string;
  overall_progress_pct: number;
  student: {
    student_id: string;
    full_name: string;
    course_id: string;
    programme: string;
    semester: number;
    onboarding?: {
      prior_exposure: string;
      primary_objective: string;
      target_proficiency: string;
      explanation_preference: string;
      tutor_assistance_preference: string;
      daily_time_commitment: string;
      baseline_source: string;
      self_vs_diagnostic_delta: number | null;
    } | null;
  };
  mastery_states: MasteryItem[];
  active_misconceptions: {
    misconception_id: string;
    concept_id: string;
    code: string;
    summary: string;
    occurrences: number;
    detected_by: string;
  }[];
  recent_history: {
    event_id: string;
    source_team: string;
    event_type: string;
    modality: string;
    score: number;
    occurred_at: string;
  }[];
}

interface Snapshot {
  snapshot_id: number;
  overall_progress_pct: number;
  captured_at: string;
}

interface RetentionItem {
  concept_id: string;
  stored_mastery: number;
  decayed_mastery_now: number;
  projected_7d_mastery: number;
  projected_14d_mastery: number;
  days_since_evidence: number;
  days_until_review_needed: number | null;
  review_urgency: "CRITICAL" | "DUE_SOON" | "STABLE";
}

interface RetentionForecast {
  urgent_review_queue: string[];
  forecasts: RetentionItem[];
  duration_us: number;
}

interface StudyStep {
  rank: number;
  concept_id: string;
  current_mastery: number;
  target_mastery: number;
  prereq_readiness: number;
  downstream_unlocks: number;
  estimated_minutes: number;
  priority_score: number;
}

interface WhatIfResult {
  concept_id: string;
  simulated_score: number;
  before_progress_pct: number;
  after_progress_pct: number;
  progress_gain_pct: number;
  newly_unblocked_concepts: string[];
}

interface SimulatePathOut {
  study_queue: StudyStep[];
  what_if: WhatIfResult | null;
  duration_us: number;
}

interface StudyPlanOut {
  daily_pace: string;
  pedagogical_profile: string;
  urgent_review_count: number;
  plan_days: {
    day: number;
    concept_id: string;
    focus_mode: string;
    estimated_minutes: number;
    recommendation: string;
  }[];
}

function StudentDetailInner({ studentId }: { studentId: string }) {
  const sp = useSearchParams();
  const courseId = sp.get("course") || "CS301_WAD";
  const [bundle, setBundle] = useState<ContextBundle | null>(null);
  const [history, setHistory] = useState<Snapshot[]>([]);
  const [forecast, setForecast] = useState<RetentionForecast | null>(null);
  const [simOut, setSimOut] = useState<SimulatePathOut | null>(null);
  const [studyPlan, setStudyPlan] = useState<StudyPlanOut | null>(null);
  const [briefBullets, setBriefBullets] = useState<string[]>([]);
  const [whatIfCid, setWhatIfCid] = useState<string>("");
  const [whatIfScore, setWhatIfScore] = useState<number>(0.9);
  const [tierFilter, setTierFilter] = useState("ALL");
  const [err, setErr] = useState("");

  useEffect(() => {
    Promise.all([
      apiFetch<ContextBundle>(
        `/api/v1/students/${encodeURIComponent(studentId)}/context-bundle?course_id=${encodeURIComponent(courseId)}`
      ),
      apiFetch<{ snapshots: Snapshot[] }>(
        `/api/v1/students/${encodeURIComponent(studentId)}/history?course_id=${encodeURIComponent(courseId)}`
      ),
      apiFetch<RetentionForecast>(
        `/api/v1/students/${encodeURIComponent(studentId)}/retention-forecast?course_id=${encodeURIComponent(courseId)}`
      ).catch(() => null),
      apiFetch<SimulatePathOut>(
        `/api/v1/students/${encodeURIComponent(studentId)}/simulate-path?course_id=${encodeURIComponent(courseId)}`,
        { method: "POST", body: JSON.stringify({ course_id: courseId }) }
      ).catch(() => null),
    ])
      .then(([b, h, fc, sim]) => {
        setBundle(b);
        setHistory(h.snapshots);
        if (fc) setForecast(fc);
        if (sim) {
          setSimOut(sim);
          if (sim.study_queue.length > 0) setWhatIfCid(sim.study_queue[0].concept_id);
        } else if (b.mastery_states.length > 0) {
          setWhatIfCid(b.mastery_states[0].concept_id);
        }
      })
      .catch((e) => setErr(String(e)));
  }, [studentId, courseId]);

  async function runWhatIf(e: React.FormEvent) {
    e.preventDefault();
    if (!whatIfCid) return;
    const res = await apiFetch<SimulatePathOut>(
      `/api/v1/students/${encodeURIComponent(studentId)}/simulate-path?course_id=${encodeURIComponent(courseId)}`,
      {
        method: "POST",
        body: JSON.stringify({
          course_id: courseId,
          what_if_concept_id: whatIfCid,
          what_if_score: whatIfScore,
        }),
      }
    );
    setSimOut(res);
  }

  async function loadAiCoach() {
    const [brief, plan] = await Promise.all([
      apiFetch<{ bullets: string[] }>("/agents/journey-brief", {
        method: "POST",
        body: JSON.stringify({ student_id: studentId, course_id: courseId }),
      }),
      apiFetch<StudyPlanOut>("/agents/study-plan", {
        method: "POST",
        body: JSON.stringify({ student_id: studentId, course_id: courseId }),
      }),
    ]);
    setBriefBullets(brief.bullets);
    setStudyPlan(plan);
  }

  if (err) return <div className="p-4 bg-red-50 border border-red-300 text-red-800 rounded">{err}</div>;
  if (!bundle) return <div className="p-6 text-sm text-slate-600">Loading student journey...</div>;

  const visibleMasteries =
    tierFilter === "ALL" ? bundle.mastery_states : bundle.mastery_states.filter((m) => m.tier === tierFilter);

  const urgencyBadge = (u: string) =>
    u === "CRITICAL"
      ? "bg-[#FDF1EE] text-[#B84A27] border-red-300"
      : u === "DUE_SOON"
      ? "bg-[#FBF5E8] text-[#B47B1B] border-amber-300"
      : "bg-[#EBF5F3] text-[#1E6B47] border-teal-300";

  return (
    <div className="space-y-6">
      <div className="bg-[#0F223A] text-white rounded-lg p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="text-xs font-mono text-teal-300">
            {bundle.student.student_id} · {bundle.student.course_id} · Sem {bundle.student.semester} · trace: {bundle.trace_id}
          </div>
          <h2 className="text-2xl font-bold mt-1">{bundle.student.full_name}</h2>
          <p className="text-xs text-slate-300">{bundle.student.programme}</p>
        </div>
        <div className="text-right space-y-1">
          <div className="text-xs uppercase text-teal-300 font-semibold">Overall Progress</div>
          <div className="text-3xl font-bold">{bundle.overall_progress_pct}%</div>
          <div className="flex items-center justify-end gap-3">
            <button
              onClick={loadAiCoach}
              className="px-3 py-1 rounded bg-[#5E439C] text-white text-xs font-semibold hover:opacity-90"
            >
              Generate AI 7-Day Study Plan
            </button>
            <Link href={`/courses/${bundle.student.course_id}/dag`} className="text-xs underline text-amber-300">
              DAG Studio →
            </Link>
          </div>
        </div>
      </div>

      {bundle.student.onboarding && (
        <div className="bg-white border border-[#D8D3C8] rounded-lg p-4 grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
          <div>
            <span className="text-slate-500">Prior Exposure</span>
            <div className="font-bold">{bundle.student.onboarding.prior_exposure}</div>
          </div>
          <div>
            <span className="text-slate-500">Target Proficiency</span>
            <div className="font-bold">{bundle.student.onboarding.target_proficiency}</div>
          </div>
          <div>
            <span className="text-slate-500">Tutor Style / Pace</span>
            <div className="font-bold">
              {bundle.student.onboarding.tutor_assistance_preference} · {bundle.student.onboarding.daily_time_commitment}
            </div>
          </div>
          <div>
            <span className="text-slate-500">Diagnostic Baseline</span>
            <div className="font-bold text-[#0F6A6B]">
              {bundle.student.onboarding.baseline_source} (Δ {bundle.student.onboarding.self_vs_diagnostic_delta ?? 0})
            </div>
          </div>
        </div>
      )}

      {(briefBullets.length > 0 || studyPlan) && (
        <div className="bg-[#F2EFFA] border border-[#5E439C] rounded-lg p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="text-xs font-bold uppercase text-[#5E439C]">AI Study Coach (MCP Grounded)</span>
              <h3 className="font-bold text-[#0F223A]">Grounded Evidence Brief &amp; 7-Day Adaptive Schedule</h3>
            </div>
            {studyPlan && (
              <span className="text-xs font-mono text-[#5E439C]">
                {studyPlan.pedagogical_profile} · {studyPlan.daily_pace}/day
              </span>
            )}
          </div>
          {briefBullets.length > 0 && (
            <ul className="list-disc pl-5 text-xs space-y-1 text-[#0F223A]">
              {briefBullets.map((b, i) => (
                <li key={i}>{b}</li>
              ))}
            </ul>
          )}
          {studyPlan && (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
              {studyPlan.plan_days.map((d) => (
                <div key={d.day} className="p-3 rounded bg-white border border-[#D8D3C8] space-y-1">
                  <div className="flex justify-between font-bold text-[#0F223A]">
                    <span>Day {d.day}</span>
                    <span className="text-[#0F6A6B]">{d.estimated_minutes}m</span>
                  </div>
                  <div className="text-[10px] font-semibold uppercase text-[#5E439C]">{d.focus_mode}</div>
                  <div className="text-[11px] text-slate-600">{d.recommendation}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {bundle.active_misconceptions.length > 0 && (
        <div className="bg-[#FDF1EE] border-l-4 border-[#B84A27] border border-[#D8D3C8] rounded-lg p-4 space-y-2">
          <div className="text-xs font-bold text-[#B84A27] uppercase">Active Misconceptions (Logged by Partner Teams)</div>
          {bundle.active_misconceptions.map((mc) => (
            <div key={mc.misconception_id} className="text-sm">
              <span className="font-mono font-bold text-[#0F223A]">{mc.concept_id}</span> ·{" "}
              <span className="font-mono text-xs bg-[#B84A27] text-white px-1.5 py-0.5 rounded">{mc.code}</span>{" "}
              ({mc.occurrences}x via {mc.detected_by}): {mc.summary}
            </div>
          ))}
        </div>
      )}

      {/* Interactive Rust What-If Simulator & Prerequisite-Ripple ROI Study Queue */}
      {simOut && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 space-y-3">
            <div>
              <span className="text-xs font-bold uppercase text-[#0F6A6B]">Rust Engine Simulation (&lt;1 ms)</span>
              <h3 className="font-bold text-[#0F223A]">Interactive &ldquo;What-If&rdquo; Prerequisite Unlock Simulator</h3>
            </div>
            <form onSubmit={runWhatIf} className="flex flex-wrap items-end gap-3 text-xs">
              <label className="block flex-1 min-w-[180px]">
                <span className="font-medium">Practice Concept</span>
                <select
                  value={whatIfCid}
                  onChange={(e) => setWhatIfCid(e.target.value)}
                  className="mt-1 w-full p-2 border rounded bg-white"
                >
                  {bundle.mastery_states.map((m) => (
                    <option key={m.concept_id} value={m.concept_id}>
                      {m.name} ({Math.round(m.mastery * 100)}%)
                    </option>
                  ))}
                </select>
              </label>
              <label className="block w-36">
                <span className="font-medium">Simulated Score: {Math.round(whatIfScore * 100)}%</span>
                <input
                  type="range"
                  min="0.50"
                  max="1.00"
                  step="0.05"
                  value={whatIfScore}
                  onChange={(e) => setWhatIfScore(parseFloat(e.target.value))}
                  className="mt-2 w-full"
                />
              </label>
              <button className="px-4 py-2 rounded bg-[#0F223A] text-white font-semibold hover:bg-[#0F6A6B]">
                Simulate Unlock
              </button>
            </form>
            {simOut.what_if && (
              <div className="p-3 rounded bg-[#EBF5F3] border border-[#0F6A6B] text-xs space-y-1.5">
                <div className="font-bold text-[#0F223A]">
                  Projected Readiness: {simOut.what_if.before_progress_pct}% → {simOut.what_if.after_progress_pct}%{" "}
                  <span className="text-[#1E6B47]">(+{simOut.what_if.progress_gain_pct}%)</span>
                </div>
                <div className="text-slate-700">
                  Newly Unblocked Downstream Concepts:{" "}
                  {simOut.what_if.newly_unblocked_concepts.length > 0 ? (
                    <span className="font-mono font-bold text-[#0F6A6B]">
                      {simOut.what_if.newly_unblocked_concepts.join(", ")}
                    </span>
                  ) : (
                    <span>None newly unlocked from this concept alone</span>
                  )}
                </div>
              </div>
            )}
          </div>

          <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 space-y-3">
            <div className="flex justify-between items-center">
              <div>
                <span className="text-xs font-bold uppercase text-[#B47B1B]">Prerequisite-Ripple ROI</span>
                <h3 className="font-bold text-[#0F223A]">Optimal Next Concepts</h3>
              </div>
              <span className="text-[11px] font-mono text-slate-500">{simOut.duration_us} µs</span>
            </div>
            <div className="space-y-2 text-xs">
              {simOut.study_queue.map((st) => (
                <div
                  key={st.concept_id}
                  className="flex items-center justify-between p-2 rounded bg-[#FAF8F4] border border-[#D8D3C8]"
                >
                  <div>
                    <span className="font-bold text-[#0F223A]">#{st.rank} {st.concept_id}</span>{" "}
                    <span className="text-slate-500">
                      ({Math.round(st.current_mastery * 100)}% / τ={Math.round(st.target_mastery * 100)}%)
                    </span>
                  </div>
                  <div className="font-mono text-[11px] text-[#0F6A6B]">
                    unlocks {st.downstream_unlocks} · ~{st.estimated_minutes}m
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Ebbinghaus Spaced-Repetition Forgetting Curve Forecast */}
      {forecast && (
        <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <span className="text-xs font-bold uppercase text-[#B84A27]">Predictive Ebbinghaus Decay</span>
              <h3 className="font-bold text-[#0F223A]">Forgetting Curve Forecast &amp; Spaced-Repetition Queue</h3>
            </div>
            <span className="text-xs font-mono text-slate-500">
              {forecast.urgent_review_queue.length} urgent reviews · computed in {forecast.duration_us} µs
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-[#F3EFE6] text-[#0F223A] text-left">
                <tr>
                  <th className="p-2">Concept</th>
                  <th className="p-2">Now</th>
                  <th className="p-2">+7 Days</th>
                  <th className="p-2">+14 Days</th>
                  <th className="p-2">Days Left (&lt;70%)</th>
                  <th className="p-2">Urgency</th>
                </tr>
              </thead>
              <tbody>
                {forecast.forecasts.slice(0, 8).map((f) => (
                  <tr key={f.concept_id} className="border-t border-[#D8D3C8]">
                    <td className="p-2 font-mono font-semibold">{f.concept_id}</td>
                    <td className="p-2 font-bold">{Math.round(f.decayed_mastery_now * 100)}%</td>
                    <td className="p-2">{Math.round(f.projected_7d_mastery * 100)}%</td>
                    <td className="p-2 text-slate-600">{Math.round(f.projected_14d_mastery * 100)}%</td>
                    <td className="p-2 font-mono">
                      {f.days_until_review_needed !== null ? `${f.days_until_review_needed}d` : "Safe"}
                    </td>
                    <td className="p-2">
                      <span className={`px-2 py-0.5 rounded border text-[10px] font-bold ${urgencyBadge(f.review_urgency)}`}>
                        {f.review_urgency}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-bold text-[#0F223A]">Concept-Level Mastery &amp; Prerequisite Readiness</h3>
          <div className="flex flex-wrap gap-1.5 text-xs">
            {["ALL", "Mastered", "Proficient", "Developing", "Needs Remediation", "Prereq-Locked"].map((t) => (
              <button
                key={t}
                onClick={() => setTierFilter(t)}
                className={`px-2.5 py-1 rounded font-semibold ${
                  tierFilter === t ? "bg-[#0F223A] text-white" : "bg-[#FAF8F4] border border-[#D8D3C8]"
                }`}
              >
                {t}
              </button>
            ))}
          </div>
        </div>
        <div className="space-y-3">
          {visibleMasteries.map((m) => {
            const pct = Math.round(m.mastery * 100);
            return (
              <div key={m.concept_id} className="space-y-1">
                <div className="flex flex-wrap items-center justify-between text-xs">
                  <div>
                    <span className="font-bold text-[#0F223A]">{m.name}</span>{" "}
                    <span className="font-mono text-slate-500">({m.concept_id})</span>
                    {m.prereq_blocked && m.blocking_prereq && (
                      <span className="ml-2 px-1.5 py-0.5 rounded bg-[#FBF5E8] text-[#B47B1B] font-semibold border border-amber-300">
                        Blocked by {m.blocking_prereq}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-bold">{pct}%</span>
                    <span className={`px-2 py-0.5 rounded text-[11px] font-semibold ${tierColor(m.tier)}`}>{m.tier}</span>
                  </div>
                </div>
                <div className="w-full h-3 rounded bg-[#F3EFE6] overflow-hidden relative">
                  <div className={`h-full ${barColor(m.tier)}`} style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-white border border-[#D8D3C8] rounded-lg p-4">
          <h3 className="font-bold text-[#0F223A] text-sm mb-3">Longitudinal Snapshots ({history.length})</h3>
          <div className="space-y-2 text-xs">
            {history.map((h, i) => (
              <div key={h.snapshot_id} className="flex justify-between p-2 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
                <span className="font-mono">
                  Step #{i + 1} · {h.captured_at.slice(0, 10)}
                </span>
                <span className="font-bold text-[#0F6A6B]">{h.overall_progress_pct}% overall</span>
              </div>
            ))}
          </div>
        </div>
        <div className="bg-white border border-[#D8D3C8] rounded-lg p-4">
          <h3 className="font-bold text-[#0F223A] text-sm mb-3">Recent Evidence Ledger</h3>
          <div className="space-y-2 text-xs">
            {bundle.recent_history.map((ev) => (
              <div key={ev.event_id} className="flex justify-between p-2 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
                <div>
                  <span className="font-bold text-[#0F223A]">{ev.event_type}</span>{" "}
                  <span className="text-slate-500">
                    ({ev.modality} · {ev.source_team})
                  </span>
                </div>
                <span className="font-mono font-bold text-[#0F6A6B]">{Math.round(ev.score * 100)}%</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export default function StudentDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <Suspense fallback={<div className="p-6 text-sm">Loading...</div>}>
      <StudentDetailInner studentId={id} />
    </Suspense>
  );
}
