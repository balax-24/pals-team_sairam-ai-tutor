"use client";

import { useState } from "react";
import { apiFetch } from "@/lib/api";

export default function PlaygroundPage() {
  const [studentId, setStudentId] = useState("STU-2026-042");
  const [courseId, setCourseId] = useState("CS301_WAD");
  const [out, setOut] = useState<string>("");
  const [latency, setLatency] = useState<number | null>(null);

  async function fetchContext() {
    const t0 = performance.now();
    const res = await apiFetch(`/api/v1/students/${encodeURIComponent(studentId)}/context-bundle?course_id=${encodeURIComponent(courseId)}&view=tutor`);
    setLatency(Math.round(performance.now() - t0));
    setOut(JSON.stringify(res, null, 2));
  }

  async function simulateTutorPass() {
    const t0 = performance.now();
    const res = await apiFetch("/api/v1/events", {
      method: "POST",
      body: JSON.stringify({
        idempotency_key: `playground_${studentId}_${Date.now()}`,
        student_id: studentId,
        course_id: courseId,
        source_team: "TEAM_3_KCG",
        event_type: "TUTOR_CHECK_COMPLETED",
        modality: "tutor_check",
        occurred_at: new Date().toISOString(),
        normalized_score: 0.9,
        concept_attributions: [{ concept_id: courseId === "CS301_WAD" ? "js_form_validation" : "react_hooks_effects", weight: 1.0 }],
        evidence: { summary: "Playground Socratic verification passed" },
      }),
    });
    setLatency(Math.round(performance.now() - t0));
    setOut(JSON.stringify(res, null, 2));
  }

  return (
    <div className="space-y-5">
      <div>
        <span className="text-xs font-bold uppercase text-[#0F6A6B]">Team 2 (SVCE) &amp; Team 3 (KCG) Sandbox</span>
        <h2 className="text-2xl font-bold text-[#0F223A]">Partner Integration API Playground</h2>
      </div>
      <div className="bg-white border border-[#D8D3C8] rounded-lg p-4 flex flex-wrap items-end gap-3 text-xs">
        <label className="block">
          <span className="font-medium">Student ID</span>
          <input value={studentId} onChange={(e) => setStudentId(e.target.value)} className="mt-1 p-2 border rounded" />
        </label>
        <label className="block">
          <span className="font-medium">Course ID</span>
          <select value={courseId} onChange={(e) => setCourseId(e.target.value)} className="mt-1 p-2 border rounded bg-white">
            <option value="CS301_WAD">CS301_WAD</option>
            <option value="CS302_RNM">CS302_RNM</option>
          </select>
        </label>
        <button onClick={fetchContext} className="px-4 py-2 rounded bg-[#0F223A] text-white font-semibold">
          GET /context-bundle
        </button>
        <button onClick={simulateTutorPass} className="px-4 py-2 rounded bg-[#0F6A6B] text-white font-semibold">
          POST /events (Simulate KCG Tutor Check)
        </button>
        {latency !== null && (
          <span className="px-2.5 py-1 rounded bg-[#EBF5F3] text-[#1E6B47] font-mono font-bold">
            {latency} ms round-trip
          </span>
        )}
      </div>
      {out && (
        <pre className="p-4 rounded-lg bg-[#0F223A] text-teal-100 text-xs overflow-x-auto max-h-[500px]">{out}</pre>
      )}
    </div>
  );
}
