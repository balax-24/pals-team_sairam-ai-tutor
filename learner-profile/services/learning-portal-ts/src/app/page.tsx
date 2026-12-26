"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface StudentRow {
  student_id: string;
  full_name: string;
  semester: number;
  primary_course_id: string;
  archetype: string;
  overall_progress_pct: number;
  gap_count: number;
  blocked_count: number;
}

interface CourseRow {
  course_id: string;
  title: string;
  concept_count: number;
  edge_count: number;
}

interface PluginRow {
  plugin_slot: string;
  active_plugin_id: string;
  circuit_state: string;
  kill_switch_enabled: boolean;
}

export default function HomePage() {
  const [courseFilter, setCourseFilter] = useState<string>("ALL");
  const [students, setStudents] = useState<StudentRow[]>([]);
  const [courses, setCourses] = useState<CourseRow[]>([]);
  const [plugins, setPlugins] = useState<PluginRow[]>([]);
  const [error, setError] = useState<string>("");

  useEffect(() => {
    Promise.all([
      apiFetch<{ students: StudentRow[] }>("/api/v1/students"),
      apiFetch<{ courses: CourseRow[] }>("/api/v1/courses"),
      apiFetch<{ plugins: PluginRow[] }>("/api/v1/plugins"),
    ])
      .then(([s, c, p]) => {
        setStudents(s.students);
        setCourses(c.courses);
        setPlugins(p.plugins);
      })
      .catch((e) => setError(String(e)));
  }, []);

  const visible =
    courseFilter === "ALL"
      ? students
      : students.filter((s) => s.primary_course_id === courseFilter);

  return (
    <div className="space-y-6">
      {error && (
        <div className="p-3 rounded border border-red-300 bg-red-50 text-red-800 text-sm">
          API connection notice: {error}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="p-4 rounded-lg bg-white border border-[#D8D3C8] border-t-4 border-t-[#0F6A6B]">
          <div className="text-xs font-semibold text-slate-500">ACTIVE COURSES</div>
          <div className="text-2xl font-bold text-[#0F223A] mt-1">{courses.length}</div>
          <div className="text-xs text-slate-500 mt-1">CS301_WAD &amp; CS302_RNM</div>
        </div>
        <div className="p-4 rounded-lg bg-white border border-[#D8D3C8] border-t-4 border-t-[#B84A27]">
          <div className="text-xs font-semibold text-slate-500">TRACKED STUDENTS</div>
          <div className="text-2xl font-bold text-[#0F223A] mt-1">{students.length}</div>
          <div className="text-xs text-slate-500 mt-1">4 longitudinal archetypes</div>
        </div>
        <div className="p-4 rounded-lg bg-white border border-[#D8D3C8] border-t-4 border-t-[#B47B1B]">
          <div className="text-xs font-semibold text-slate-500">PREREQ-BLOCKED LEARNERS</div>
          <div className="text-2xl font-bold text-[#B84A27] mt-1">
            {students.filter((s) => s.blocked_count > 0).length}
          </div>
          <div className="text-xs text-slate-500 mt-1">Flagged automatically by Rust DAG</div>
        </div>
        <div className="p-4 rounded-lg bg-white border border-[#D8D3C8] border-t-4 border-t-[#5E439C]">
          <div className="text-xs font-semibold text-slate-500">PLUGIN HEALTH</div>
          <div className="text-sm font-bold text-[#1E6B47] mt-1">
            {plugins.filter((p) => p.circuit_state === "CLOSED").length}/{plugins.length} CLOSED
          </div>
          <div className="text-xs text-slate-500 mt-1">PA-BKT + Temporal HITL Ready</div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {courses.map((c) => (
          <div key={c.course_id} className="p-4 rounded-lg bg-white border border-[#D8D3C8] flex items-center justify-between">
            <div>
              <div className="text-xs font-mono font-bold text-[#0F6A6B]">{c.course_id}</div>
              <div className="font-bold text-[#0F223A]">{c.title}</div>
              <div className="text-xs text-slate-500">
                {c.concept_count} concepts · {c.edge_count} prerequisite links
              </div>
            </div>
            <Link
              href={`/courses/${c.course_id}/dag`}
              className="px-3 py-1.5 rounded bg-[#0F223A] text-white text-xs font-semibold hover:bg-[#0F6A6B]"
            >
              Open DAG Studio
            </Link>
          </div>
        ))}
      </div>

      <div className="bg-white rounded-lg border border-[#D8D3C8] overflow-hidden">
        <div className="px-4 py-3 bg-[#F3EFE6] border-b border-[#D8D3C8] flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-bold text-[#0F223A]">Cohort Learning Profiles</h2>
          <div className="flex gap-2 text-xs">
            {["ALL", "CS301_WAD", "CS302_RNM"].map((cid) => (
              <button
                key={cid}
                onClick={() => setCourseFilter(cid)}
                className={`px-3 py-1 rounded font-semibold ${
                  courseFilter === cid ? "bg-[#0F223A] text-white" : "bg-white border border-[#D8D3C8]"
                }`}
              >
                {cid}
              </button>
            ))}
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#0F223A] text-white text-xs text-left">
              <tr>
                <th className="p-3">Student ID</th>
                <th className="p-3">Name</th>
                <th className="p-3">Course</th>
                <th className="p-3">Archetype</th>
                <th className="p-3">Progress</th>
                <th className="p-3">Gaps / Blocked</th>
                <th className="p-3">Action</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((s) => (
                <tr key={s.student_id} className="border-t border-[#D8D3C8] hover:bg-[#FAF8F4]">
                  <td className="p-3 font-mono text-xs font-bold">{s.student_id}</td>
                  <td className="p-3 font-medium">{s.full_name}</td>
                  <td className="p-3 font-mono text-xs">{s.primary_course_id}</td>
                  <td className="p-3 text-xs">{s.archetype}</td>
                  <td className="p-3 font-bold text-[#0F6A6B]">{s.overall_progress_pct}%</td>
                  <td className="p-3 text-xs">
                    <span className="text-[#B84A27] font-semibold">{s.gap_count} gaps</span> ·{" "}
                    <span className="text-[#5E439C] font-semibold">{s.blocked_count} blocked</span>
                  </td>
                  <td className="p-3">
                    <Link
                      href={`/students/${s.student_id}?course=${s.primary_course_id}`}
                      className="text-xs font-semibold text-[#0F6A6B] hover:underline"
                    >
                      Inspect Journey →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
