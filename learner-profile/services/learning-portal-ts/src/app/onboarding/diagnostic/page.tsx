"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";

interface DiagQuestion {
  question_id: string;
  concept_id: string;
  prompt: string;
  options: string[];
}

function DiagnosticContent() {
  const params = useSearchParams();
  const studentId = params.get("student_id") || "STU-2026-101";
  const courseId = params.get("course_id") || "CS301_WAD";
  const [questions, setQuestions] = useState<DiagQuestion[]>([]);
  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [result, setResult] = useState<{ score_pct: number; self_vs_diagnostic_delta: number; baseline_source: string } | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (typeof window !== "undefined") {
      const cached = sessionStorage.getItem(`diag_${studentId}_${courseId}`);
      if (cached) {
        setQuestions(JSON.parse(cached));
      }
    }
  }, [studentId, courseId]);

  async function submitDiag(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      const payload = {
        course_id: courseId,
        answers: questions.map((q) => ({
          question_id: q.question_id,
          concept_id: q.concept_id,
          selected_index: answers[q.question_id] ?? 0,
        })),
      };
      const res = await apiFetch<{ score_pct: number; self_vs_diagnostic_delta: number; baseline_source: string }>(
        `/api/v1/students/${encodeURIComponent(studentId)}/diagnostic-baseline`,
        { method: "POST", body: JSON.stringify(payload) }
      );
      setResult(res);
    } catch (e2) {
      setErr(String(e2));
    }
  }

  return (
    <div className="max-w-3xl mx-auto bg-white border border-[#D8D3C8] rounded-lg p-6 space-y-5">
      <div>
        <span className="text-xs font-bold uppercase text-[#0F6A6B]">Mandatory Post-Onboarding Step</span>
        <h2 className="text-xl font-bold text-[#0F223A]">
          Short Diagnostic Assessment — {studentId} ({courseId})
        </h2>
        <p className="text-sm text-slate-600">
          Establishes verified topic-wise competency rather than relying solely on self-reported ratings.
        </p>
      </div>

      {err && <div className="p-3 bg-red-50 border border-red-300 text-red-800 text-sm rounded">{err}</div>}

      {result ? (
        <div className="p-5 rounded bg-[#EBF5F3] border border-[#0F6A6B] space-y-3">
          <div className="font-bold text-[#0F6A6B] text-lg">
            Baseline Verified ({result.baseline_source})
          </div>
          <div className="text-sm text-slate-800">
            Diagnostic Score: <b>{result.score_pct}%</b> · Self-vs-Diagnostic Calibration Delta:{" "}
            <b>{result.self_vs_diagnostic_delta}</b>
          </div>
          <Link
            href={`/students/${encodeURIComponent(studentId)}?course=${encodeURIComponent(courseId)}`}
            className="inline-block px-4 py-2 rounded bg-[#0F223A] text-white text-sm font-semibold"
          >
            View Student Learning Journey →
          </Link>
        </div>
      ) : (
        <form onSubmit={submitDiag} className="space-y-4">
          {questions.length === 0 && (
            <p className="text-sm text-slate-500">
              No diagnostic questions loaded from session. Submit the{" "}
              <Link href="/onboarding" className="text-[#0F6A6B] underline">onboarding form</Link> first.
            </p>
          )}
          {questions.map((q, idx) => (
            <div key={q.question_id} className="p-4 rounded bg-[#FAF8F4] border border-[#D8D3C8] space-y-2">
              <div className="text-xs font-mono text-[#0F6A6B]">
                Q{idx + 1} · concept: {q.concept_id}
              </div>
              <div className="font-semibold text-sm text-[#0F223A]">{q.prompt}</div>
              <div className="space-y-1">
                {q.options.map((opt, oIdx) => (
                  <label key={oIdx} className="flex items-center gap-2 text-sm cursor-pointer">
                    <input
                      type="radio"
                      name={q.question_id}
                      checked={(answers[q.question_id] ?? -1) === oIdx}
                      onChange={() => setAnswers({ ...answers, [q.question_id]: oIdx })}
                      required
                    />
                    <span>{opt}</span>
                  </label>
                ))}
              </div>
            </div>
          ))}
          {questions.length > 0 && (
            <button className="w-full py-2.5 rounded bg-[#0F223A] text-white font-bold hover:bg-[#0F6A6B]">
              Verify Topic-Wise Competency
            </button>
          )}
        </form>
      )}
    </div>
  );
}

export default function DiagnosticPage() {
  return (
    <Suspense fallback={<div className="p-6 text-sm">Loading diagnostic...</div>}>
      <DiagnosticContent />
    </Suspense>
  );
}
