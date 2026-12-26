"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";

interface GalaxyConcept {
  concept_id: string;
  topic_id: string;
  name: string;
  difficulty: number;
  target_mastery: number;
}

interface GalaxyEdge {
  from: string;
  to: string;
  kind: string;
}

interface MasteryState {
  concept_id: string;
  mastery: number;
  tier: string;
  prereq_blocked: boolean;
}

export default function KnowledgeGalaxyPage() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [courseId, setCourseId] = useState("CS301_WAD");
  const [studentId, setStudentId] = useState("STU-2026-042");
  const [week, setWeek] = useState(16);
  const [autoSpin, setAutoSpin] = useState(true);
  const [selected, setSelected] = useState<string>("js_async_fetch");
  const [dag, setDag] = useState<{ concepts: GalaxyConcept[]; prerequisites: GalaxyEdge[] } | null>(null);
  const [masteryMap, setMasteryMap] = useState<Map<string, MasteryState>>(new Map());
  const rotRef = useRef({ yaw: 0.45, pitch: 0.25, dragging: false, lx: 0, ly: 0 });

  useEffect(() => {
    Promise.all([
      apiFetch<{ concepts: GalaxyConcept[]; prerequisites: GalaxyEdge[] }>(`/api/v1/courses/${courseId}/dag`),
      apiFetch<{ mastery_states: MasteryState[] }>(`/api/v1/students/${studentId}/context-bundle?course_id=${courseId}`),
    ])
      .then(([d, b]) => {
        setDag(d);
        const mp = new Map<string, MasteryState>();
        b.mastery_states.forEach((m) => mp.set(m.concept_id, m));
        setMasteryMap(mp);
        if (d.concepts.length > 0) setSelected(d.concepts[Math.min(7, d.concepts.length - 1)].concept_id);
      })
      .catch(() => {});
  }, [courseId, studentId]);

  useEffect(() => {
    if (!dag || !canvasRef.current) return;
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    // Deterministic spherical/layered 3D coordinates
    const n = dag.concepts.length;
    const coords = new Map<string, { x: number; y: number; z: number }>();
    dag.concepts.forEach((c, i) => {
      const t = (i / Math.max(1, n - 1)) * 2 - 1;
      const angle = i * 2.3999632; // Golden-angle spiral on 3D cylinder/shell
      coords.set(c.concept_id, {
        x: t * 230,
        y: Math.sin(angle) * 125,
        z: Math.cos(angle) * 125,
      });
    });

    let raf = 0;
    const render = () => {
      if (autoSpin && !rotRef.current.dragging) {
        rotRef.current.yaw += 0.004;
      }
      const w = canvas.width;
      const h = canvas.height;
      ctx.fillStyle = "#081426";
      ctx.fillRect(0, 0, w, h);

      const cy = Math.cos(rotRef.current.yaw);
      const sy = Math.sin(rotRef.current.yaw);
      const cp = Math.cos(rotRef.current.pitch);
      const sp = Math.sin(rotRef.current.pitch);

      const proj = new Map<string, { sx: number; sy: number; z: number; scale: number }>();
      dag.concepts.forEach((c) => {
        const p = coords.get(c.concept_id)!;
        const rx = p.x * cy - p.z * sy;
        const rz1 = p.x * sy + p.z * cy;
        const ry = p.y * cp - rz1 * sp;
        const rz = p.y * sp + rz1 * cp;
        const fov = 560 / (560 + rz);
        proj.set(c.concept_id, { sx: w / 2 + rx * fov, sy: h / 2 + ry * fov, z: rz, scale: fov });
      });

      // Draw 3D prerequisite energy beams
      dag.prerequisites.forEach((e) => {
        const a = proj.get(e.from);
        const b = proj.get(e.to);
        if (!a || !b) return;
        const hl = e.from === selected || e.to === selected;
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.lineTo(b.sx, b.sy);
        ctx.strokeStyle = hl ? "#2DD4BF" : e.kind === "SOFT_PREREQ" ? "rgba(245,158,11,0.38)" : "rgba(148,163,184,0.35)";
        ctx.lineWidth = hl ? 2.2 : 1.1;
        ctx.stroke();
      });

      // Depth-sorted 3D nodes scaled by semester scrubber (week 1..16)
      const timeFactor = week / 16;
      const sorted = [...dag.concepts].sort((a, b) => (proj.get(b.concept_id)?.z ?? 0) - (proj.get(a.concept_id)?.z ?? 0));
      sorted.forEach((c) => {
        const p = proj.get(c.concept_id)!;
        const st = masteryMap.get(c.concept_id);
        const m = Math.max(0.15, (st?.mastery ?? 0.3) * (0.35 + 0.65 * timeFactor));
        const r = (9 + m * 12) * p.scale;
        const isSel = c.concept_id === selected;
        const color = st?.prereq_blocked
          ? "#F59E0B"
          : m >= 0.8
          ? "#10B981"
          : m >= 0.55
          ? "#14B8A6"
          : "#F43F5E";

        ctx.beginPath();
        ctx.arc(p.sx, p.sy, r, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
        ctx.lineWidth = isSel ? 3 : 1.2;
        ctx.strokeStyle = isSel ? "#FFFFFF" : "#0F223A";
        ctx.stroke();

        ctx.fillStyle = isSel ? "#FFFFFF" : "rgba(241,245,249,0.85)";
        ctx.font = `${isSel ? "bold " : ""}${Math.round(10 * p.scale)}px monospace`;
        ctx.fillText(`${c.concept_id} (${Math.round(m * 100)}%)`, p.sx + r + 4, p.sy + 3);
      });

      raf = requestAnimationFrame(render);
    };
    raf = requestAnimationFrame(render);
    return () => cancelAnimationFrame(raf);
  }, [dag, masteryMap, week, autoSpin, selected]);

  return (
    <div className="space-y-4">
      <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <span className="text-xs font-bold uppercase text-[#5E439C]">Horizon 4 Spatial Visualization</span>
          <h2 className="text-2xl font-bold text-[#0F223A]">3D Knowledge Galaxy &amp; Semester Time-Travel</h2>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <select value={courseId} onChange={(e) => setCourseId(e.target.value)} className="p-2 border rounded bg-white">
            <option value="CS301_WAD">CS301_WAD (Web App Dev)</option>
            <option value="CS302_RNM">CS302_RNM (React &amp; RN)</option>
          </select>
          <input
            value={studentId}
            onChange={(e) => setStudentId(e.target.value)}
            className="p-2 border rounded font-mono w-36"
            placeholder="STU-2026-042"
          />
          <button
            onClick={() => setAutoSpin((s) => !s)}
            className="px-3 py-2 rounded bg-[#0F223A] text-white font-semibold"
          >
            {autoSpin ? "Pause Orbit" : "Resume Orbit"}
          </button>
        </div>
      </div>

      <div className="bg-white border border-[#D8D3C8] rounded-lg p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
          <label className="flex items-center gap-3 flex-1 min-w-[260px]">
            <span className="font-bold text-[#0F223A]">Semester Time-Travel Scrubber: Week {week}/16</span>
            <input
              type="range"
              min="1"
              max="16"
              value={week}
              onChange={(e) => setWeek(Number(e.target.value))}
              className="flex-1"
            />
          </label>
          <div className="flex gap-3 font-mono text-[11px]">
            <span className="text-emerald-600 font-bold">● Mastered</span>
            <span className="text-teal-600 font-bold">● Developing</span>
            <span className="text-amber-600 font-bold">● Prereq-Locked</span>
            <span className="text-rose-600 font-bold">● Remediation</span>
          </div>
        </div>

        <canvas
          ref={canvasRef}
          width={1080}
          height={480}
          onMouseDown={(e) => {
            rotRef.current.dragging = true;
            rotRef.current.lx = e.clientX;
            rotRef.current.ly = e.clientY;
          }}
          onMouseMove={(e) => {
            if (!rotRef.current.dragging) return;
            rotRef.current.yaw += (e.clientX - rotRef.current.lx) * 0.008;
            rotRef.current.pitch += (e.clientY - rotRef.current.ly) * 0.008;
            rotRef.current.lx = e.clientX;
            rotRef.current.ly = e.clientY;
          }}
          onMouseUp={() => {
            rotRef.current.dragging = false;
          }}
          onMouseLeave={() => {
            rotRef.current.dragging = false;
          }}
          className="w-full rounded-lg border border-[#0F223A] cursor-grab active:cursor-grabbing"
        />

        {dag && (
          <div className="flex flex-wrap gap-1.5 text-xs pt-1">
            {dag.concepts.map((c) => (
              <button
                key={c.concept_id}
                onClick={() => setSelected(c.concept_id)}
                className={`px-2 py-1 rounded font-mono ${
                  selected === c.concept_id ? "bg-[#0F223A] text-white" : "bg-[#FAF8F4] border border-[#D8D3C8]"
                }`}
              >
                {c.concept_id}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
