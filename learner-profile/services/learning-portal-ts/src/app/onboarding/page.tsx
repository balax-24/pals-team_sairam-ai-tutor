"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface ConceptItem {
  concept_id: string;
  name: string;
}

export default function OnboardingPage() {
  const router = useRouter();
  const [studentId, setStudentId] = useState("STU-2026-101");
  const [fullName, setFullName] = useState("Priya Dharshini");
  const [program, setProgram] = useState("B.E. Computer Science and Engineering");
  const [yearOfStudy, setYearOfStudy] = useState(3);
  const [courseId, setCourseId] = useState("CS301_WAD");
  const [priorExposure, setPriorExposure] = useState("Basic exposure");
  const [selfRated, setSelfRated] = useState(3);
  const [challenging, setChallenging] = useState<string[]>(["js_form_validation"]);
  const [primaryObjective, setPrimaryObjective] = useState("Develop practical skills");
  const [targetProficiency, setTargetProficiency] = useState("Mastery");
  const [explanationPref, setExplanationPref] = useState("Step-by-step");
  const [materials, setMaterials] = useState<string[]>(["Interactive exercises", "Diagrams"]);
  const [tutorAssist, setTutorAssist] = useState("Give hints");
  const [dailyTime, setDailyTime] = useState("1 hour");
  const [concepts, setConcepts] = useState<ConceptItem[]>([]);
  const [status, setStatus] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    apiFetch<{ concepts: ConceptItem[] }>(`/api/v1/courses/${courseId}/dag`)
      .then((d) => setConcepts(d.concepts))
      .catch(() => setConcepts([]));
  }, [courseId]);

  function toggleItem(list: string[], setList: (v: string[]) => void, val: string) {
    setList(list.includes(val) ? list.filter((x) => x !== val) : [...list, val]);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setStatus("");
    try {
      try {
        await apiFetch("/api/v1/students", {
          method: "POST",
          body: JSON.stringify({
            student_id: studentId,
            full_name: fullName,
            program,
            year_of_study: yearOfStudy,
            semester: yearOfStudy * 2 - 1,
            course_ids: [courseId],
          }),
        });
      } catch {
        // Student may already exist; proceed to upsert onboarding
      }

      const res = await apiFetch<{ diagnostic_questions: unknown[] }>(
        `/api/v1/students/${studentId}/onboarding`,
        {
          method: "POST",
          body: JSON.stringify({
            course_id: courseId,
            prior_exposure: priorExposure,
            self_rated_understanding: selfRated,
            challenging_concept_ids: challenging,
            primary_objective: primaryObjective,
            target_proficiency: targetProficiency,
            explanation_preference: explanationPref,
            preferred_materials: materials.length ? materials : ["Interactive exercises"],
            tutor_assistance_preference: tutorAssist,
            daily_time_commitment: dailyTime,
          }),
        }
      );
      if (typeof window !== "undefined") {
        sessionStorage.setItem(
          `diag_${studentId}_${courseId}`,
          JSON.stringify(res.diagnostic_questions)
        );
      }
      router.push(`/onboarding/diagnostic?student_id=${encodeURIComponent(studentId)}&course_id=${encodeURIComponent(courseId)}`);
    } catch (err) {
      setStatus(String(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="max-w-3xl mx-auto bg-white border border-[#D8D3C8] rounded-lg p-6 space-y-6">
      <div>
        <span className="text-xs font-bold uppercase tracking-wider text-[#B84A27]">
          Mr. Gopal&apos;s Approved 12-Question Onboarding Spec
        </span>
        <h2 className="text-2xl font-bold text-[#0F223A]">Intelligent Tutoring System — Student Onboarding</h2>
        <p className="text-sm text-slate-600 mt-1">
          Establishes starting PA-BKT priors, target mastery, and tutoring preferences, followed immediately by a short topic-wise diagnostic assessment.
        </p>
      </div>

      {status && <div className="p-3 bg-red-50 border border-red-300 text-red-800 text-sm rounded">{status}</div>}

      <form onSubmit={handleSubmit} className="space-y-6 text-sm">
        <section className="space-y-3 p-4 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
          <h3 className="font-bold text-[#0F223A]">Section 1: Student Profile (Q1–Q3)</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="block">
              <span className="font-medium">Q1a. Student ID</span>
              <input value={studentId} onChange={(e) => setStudentId(e.target.value)} required className="mt-1 w-full p-2 border rounded bg-white" />
            </label>
            <label className="block">
              <span className="font-medium">Q1b. Full Name</span>
              <input value={fullName} onChange={(e) => setFullName(e.target.value)} required className="mt-1 w-full p-2 border rounded bg-white" />
            </label>
            <label className="block">
              <span className="font-medium">Q2. Academic Programme &amp; Year</span>
              <select value={program} onChange={(e) => setProgram(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                <option>B.E. Computer Science and Engineering</option>
                <option>B.Tech Information Technology</option>
                <option>B.Tech AI &amp; Data Science</option>
              </select>
            </label>
            <label className="block">
              <span className="font-medium">Year of Study</span>
              <select value={yearOfStudy} onChange={(e) => setYearOfStudy(Number(e.target.value))} className="mt-1 w-full p-2 border rounded bg-white">
                <option value={1}>1st Year</option>
                <option value={2}>2nd Year</option>
                <option value={3}>3rd Year</option>
                <option value={4}>4th Year</option>
              </select>
            </label>
            <label className="block md:col-span-2">
              <span className="font-medium">Q3. Enrolling Course</span>
              <select value={courseId} onChange={(e) => setCourseId(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                <option value="CS301_WAD">CS301_WAD — Web Application Development (HTML, CSS, JS, PHP, MySQL)</option>
                <option value="CS302_RNM">CS302_RNM — Modern Web &amp; Mobile Frameworks (ReactJS, React Native)</option>
              </select>
            </label>
          </div>
        </section>

        <section className="space-y-3 p-4 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
          <h3 className="font-bold text-[#0F223A]">Section 2: Prior Knowledge (Q4–Q6)</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="block">
              <span className="font-medium">Q4. Studied this subject before?</span>
              <select value={priorExposure} onChange={(e) => setPriorExposure(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                {["Never", "Basic exposure", "Completed a course", "Practical experience"].map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="font-medium">Q5. Current understanding (1–5)</span>
              <select value={selfRated} onChange={(e) => setSelfRated(Number(e.target.value))} className="mt-1 w-full p-2 border rounded bg-white">
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>{n} / 5</option>
                ))}
              </select>
            </label>
          </div>
          <div>
            <span className="font-medium">Q6. Which syllabus topics do you find most challenging?</span>
            <div className="mt-2 flex flex-wrap gap-2">
              {concepts.map((c) => (
                <button
                  type="button"
                  key={c.concept_id}
                  onClick={() => toggleItem(challenging, setChallenging, c.concept_id)}
                  className={`px-2.5 py-1 rounded text-xs border ${
                    challenging.includes(c.concept_id) ? "bg-[#B84A27] text-white border-[#B84A27]" : "bg-white border-[#D8D3C8]"
                  }`}
                >
                  {c.concept_id}
                </button>
              ))}
            </div>
          </div>
        </section>

        <section className="space-y-3 p-4 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
          <h3 className="font-bold text-[#0F223A]">Section 3: Learning Objectives (Q7–Q8)</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="block">
              <span className="font-medium">Q7. Primary Objective</span>
              <select value={primaryObjective} onChange={(e) => setPrimaryObjective(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                {["Understand concepts", "Improve grades", "Prepare for exams", "Develop practical skills", "Project work"].map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="font-medium">Q8. Desired Proficiency</span>
              <select value={targetProficiency} onChange={(e) => setTargetProficiency(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                {["Basic understanding", "Application", "Advanced problem-solving", "Mastery"].map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
          </div>
        </section>

        <section className="space-y-3 p-4 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
          <h3 className="font-bold text-[#0F223A]">Section 4: Learning Preferences (Q9–Q12)</h3>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <label className="block">
              <span className="font-medium">Q9. Explanation Style</span>
              <select value={explanationPref} onChange={(e) => setExplanationPref(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                {["Step-by-step", "Real-world examples", "Theory first", "Practical demonstrations"].map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="font-medium">Q11. AI Tutor Assistance</span>
              <select value={tutorAssist} onChange={(e) => setTutorAssist(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                {["Give hints", "Explain step-by-step", "Show similar examples", "Provide complete solution"].map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="font-medium">Q12. Daily Study Time</span>
              <select value={dailyTime} onChange={(e) => setDailyTime(e.target.value)} className="mt-1 w-full p-2 border rounded bg-white">
                {["15 min", "30 min", "1 hour", "More than 1 hour per day"].map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            </label>
          </div>
          <div>
            <span className="font-medium">Q10. Preferred Materials</span>
            <div className="mt-2 flex flex-wrap gap-2">
              {["Text", "Diagrams", "Videos", "Interactive exercises"].map((m) => (
                <button
                  type="button"
                  key={m}
                  onClick={() => toggleItem(materials, setMaterials, m)}
                  className={`px-3 py-1 rounded text-xs border ${
                    materials.includes(m) ? "bg-[#0F6A6B] text-white border-[#0F6A6B]" : "bg-white border-[#D8D3C8]"
                  }`}
                >
                  {m}
                </button>
              ))}
            </div>
          </div>
        </section>

        <button
          disabled={submitting}
          className="w-full py-3 rounded bg-[#0F223A] text-white font-bold hover:bg-[#0F6A6B] transition"
        >
          {submitting ? "Saving Onboarding & Preparing Diagnostic..." : "Submit Onboarding & Start Short Diagnostic →"}
        </button>
      </form>
    </div>
  );
}
