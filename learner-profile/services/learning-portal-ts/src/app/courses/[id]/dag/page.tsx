"use client";

import { use, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";

interface DagConcept {
  concept_id: string;
  topic_id: string;
  name: string;
  difficulty: number;
  target_mastery: number;
  learning_objectives?: { id: string; bloom_level: string; text: string }[];
}

interface DagEdge {
  from: string;
  to: string;
  weight: number;
  kind: string;
}

interface DagResponse {
  course_id: string;
  title: string;
  version: string;
  is_valid: boolean;
  topological_order: string[];
  topics: { topic_id: string; name: string; order: number }[];
  concepts: DagConcept[];
  prerequisites: DagEdge[];
}

interface ConceptAnalytics {
  concept_id: string;
  name: string;
  topic_id: string;
  student_count: number;
  avg_mastery_pct: number;
  remediation_count: number;
  remediation_rate_pct: number;
  blocked_student_count: number;
  downstream_dependents: number;
  bottleneck_score: number;
}

interface CourseAnalyticsResponse {
  course_id: string;
  title: string;
  top_bottlenecks: ConceptAnalytics[];
  concepts: ConceptAnalytics[];
}

export default function CourseDagStudioPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [dag, setDag] = useState<DagResponse | null>(null);
  const [analytics, setAnalytics] = useState<CourseAnalyticsResponse | null>(null);
  const [selectedCid, setSelectedCid] = useState<string>("");
  const [fromNode, setFromNode] = useState("");
  const [toNode, setToNode] = useState("");
  const [checkMsg, setCheckMsg] = useState("");
  const [uploadMsg, setUploadMsg] = useState("");

  useEffect(() => {
    Promise.all([
      apiFetch<DagResponse>(`/api/v1/courses/${encodeURIComponent(id)}/dag`),
      apiFetch<CourseAnalyticsResponse>(`/api/v1/courses/${encodeURIComponent(id)}/analytics`).catch(() => null),
    ])
      .then(([d, a]) => {
        setDag(d);
        if (a) setAnalytics(a);
        if (d.concepts.length >= 2) {
          setFromNode(d.concepts[d.concepts.length - 1].concept_id);
          setToNode(d.concepts[0].concept_id);
          setSelectedCid(a?.top_bottlenecks[0]?.concept_id || d.concepts[0].concept_id);
        }
      })
      .catch((e) => setCheckMsg(String(e)));
  }, [id]);

  const metricsMap = useMemo(() => {
    const m = new Map<string, ConceptAnalytics>();
    analytics?.concepts.forEach((c) => m.set(c.concept_id, c));
    return m;
  }, [analytics]);

  // Compute deterministic topological layers for interactive SVG DAG rendering
  const graphLayout = useMemo(() => {
    if (!dag) return { nodes: [] as { concept: DagConcept; x: number; y: number }[], width: 960, height: 340 };
    const layerMap = new Map<string, number>();
    const order = dag.topological_order.length ? dag.topological_order : dag.concepts.map((c) => c.concept_id);
    order.forEach((cid) => layerMap.set(cid, 0));

    for (const cid of order) {
      const parents = dag.prerequisites.filter((e) => e.to === cid).map((e) => e.from);
      let maxParent = -1;
      for (const p of parents) {
        maxParent = Math.max(maxParent, layerMap.get(p) ?? 0);
      }
      layerMap.set(cid, maxParent + 1);
    }

    const cols = new Map<number, DagConcept[]>();
    dag.concepts.forEach((c) => {
      const colIdx = layerMap.get(c.concept_id) ?? 0;
      const arr = cols.get(colIdx) || [];
      arr.push(c);
      cols.set(colIdx, arr);
    });

    const maxCols = Math.max(1, ...Array.from(cols.keys())) + 1;
    const maxRows = Math.max(1, ...Array.from(cols.values()).map((a) => a.length));
    const colW = 210;
    const rowH = 74;
    const padX = 24;
    const padY = 24;
    const width = Math.max(820, maxCols * colW + padX * 2);
    const height = Math.max(280, maxRows * rowH + padY * 2);

    const nodes: { concept: DagConcept; x: number; y: number }[] = [];
    Array.from(cols.entries())
      .sort((a, b) => a[0] - b[0])
      .forEach(([colIdx, list]) => {
        const startY = (height - list.length * rowH) / 2 + rowH / 2;
        list.forEach((concept, rIdx) => {
          nodes.push({
            concept,
            x: padX + colIdx * colW + 84,
            y: startY + rIdx * rowH,
          });
        });
      });

    return { nodes, width, height };
  }, [dag]);

  const nodePos = useMemo(() => {
    const m = new Map<string, { x: number; y: number }>();
    graphLayout.nodes.forEach((n) => m.set(n.concept.concept_id, { x: n.x, y: n.y }));
    return m;
  }, [graphLayout]);

  async function testEdgeCycle(e: React.FormEvent) {
    e.preventDefault();
    if (!dag) return;
    setCheckMsg("");
    try {
      const res = await apiFetch<{ is_valid: boolean; cycle_nodes: string[]; duration_us: number }>(
        `/api/v1/courses/${encodeURIComponent(dag.course_id)}/dag/validate`,
        {
          method: "POST",
          body: JSON.stringify({
            course_id: dag.course_id,
            title: dag.title,
            version: dag.version,
            topics: dag.topics,
            concepts: dag.concepts,
            prerequisites: [...dag.prerequisites, { from: fromNode, to: toNode, weight: 0.85, kind: "HARD_PREREQ" }],
          }),
        }
      );
      if (res.is_valid) {
        setCheckMsg(`VALID DAG (${res.duration_us} µs): No cycles created.`);
      } else {
        setCheckMsg(`CYCLE BLOCKED (${res.duration_us} µs): ${res.cycle_nodes.join(" → ")}`);
      }
    } catch (err) {
      setCheckMsg(String(err));
    }
  }

  async function handleSyllabusUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !dag) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch<{
        workflow_id: string;
        approval_id: string;
        extracted_concepts?: number;
        extracted_edges?: number;
        status: string;
      }>(`/api/v1/courses/${encodeURIComponent(dag.course_id)}/ingest-syllabus`, {
        method: "POST",
        body: fd,
      });
      setUploadMsg(
        `Temporal Workflow ${res.workflow_id} staged (${res.status}): extracted ${
          res.extracted_concepts ?? 1
        } concepts & ${res.extracted_edges ?? 0} semantic links. Review in AI HITL Approvals.`
      );
    } catch (err) {
      setUploadMsg(String(err));
    }
  }

  if (!dag) return <div className="p-6 text-sm">Loading Course Concept DAG...</div>;

  const selectedConcept = dag.concepts.find((c) => c.concept_id === selectedCid) || dag.concepts[0];
  const selectedStat = selectedConcept ? metricsMap.get(selectedConcept.concept_id) : undefined;

  return (
    <div className="space-y-6">
      <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <span className="text-xs font-mono font-bold text-[#0F6A6B]">
            {dag.course_id} · v{dag.version}
          </span>
          <h2 className="text-2xl font-bold text-[#0F223A]">{dag.title}</h2>
          <p className="text-xs text-slate-600">
            Zero-Cycle Invariant:{" "}
            <b className="text-[#1E6B47]">{dag.is_valid ? "VERIFIED (Rust petgraph)" : "INVALID"}</b> ·{" "}
            {dag.concepts.length} concepts · {dag.prerequisites.length} weighted edges
          </p>
        </div>
        <label className="px-4 py-2 rounded bg-[#5E439C] text-white text-xs font-semibold cursor-pointer hover:opacity-90">
          Upload Syllabus PDF / MD (Multi-Concept HITL)
          <input type="file" accept=".pdf,.md,.txt" onChange={handleSyllabusUpload} className="hidden" />
        </label>
      </div>

      {uploadMsg && (
        <div className="p-3 rounded bg-[#F2EFFA] border border-[#5E439C] text-sm text-[#0F223A]">{uploadMsg}</div>
      )}

      {/* Interactive SVG Prerequisite DAG + Node Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 bg-white border border-[#D8D3C8] rounded-lg p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-bold text-[#0F223A] text-sm">Interactive Prerequisite Concept Graph</h3>
              <p className="text-[11px] text-slate-500">
                Click any node to inspect cohort bottlenecks, downstream unlocks &amp; Bloom objectives.
              </p>
            </div>
            <div className="flex items-center gap-3 text-[11px] text-slate-600">
              <span className="flex items-center gap-1">
                <span className="w-3 h-0.5 bg-[#0F223A] inline-block" /> HARD_PREREQ
              </span>
              <span className="flex items-center gap-1">
                <span className="w-3 h-0.5 border-t-2 border-dashed border-[#B47B1B] inline-block" /> SOFT_PREREQ
              </span>
            </div>
          </div>

          <div className="overflow-x-auto rounded border border-[#D8D3C8] bg-[#FAF8F4]">
            <svg width={graphLayout.width} height={graphLayout.height} className="block">
              <defs>
                <marker id="arrowHard" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
                  <polygon points="0 0, 8 3, 0 6" fill="#0F223A" />
                </marker>
                <marker id="arrowSoft" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
                  <polygon points="0 0, 8 3, 0 6" fill="#B47B1B" />
                </marker>
              </defs>

              {dag.prerequisites.map((e, idx) => {
                const p1 = nodePos.get(e.from);
                const p2 = nodePos.get(e.to);
                if (!p1 || !p2) return null;
                const x1 = p1.x + 80;
                const y1 = p1.y;
                const x2 = p2.x - 84;
                const y2 = p2.y;
                const cx = (x1 + x2) / 2;
                const isSoft = e.kind === "SOFT_PREREQ";
                const highlight = e.from === selectedCid || e.to === selectedCid;
                return (
                  <path
                    key={`${e.from}-${e.to}-${idx}`}
                    d={`M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`}
                    fill="none"
                    stroke={isSoft ? "#B47B1B" : highlight ? "#0F6A6B" : "#0F223A"}
                    strokeWidth={highlight ? 2.4 : 1.4}
                    strokeOpacity={highlight ? 1 : 0.45}
                    strokeDasharray={isSoft ? "5 4" : undefined}
                    markerEnd={isSoft ? "url(#arrowSoft)" : "url(#arrowHard)"}
                  />
                );
              })}

              {graphLayout.nodes.map(({ concept, x, y }) => {
                const stat = metricsMap.get(concept.concept_id);
                const isSelected = concept.concept_id === selectedCid;
                const risk = stat?.remediation_rate_pct ?? 0;
                const border = isSelected
                  ? "#0F223A"
                  : risk >= 35
                  ? "#B84A27"
                  : risk >= 15
                  ? "#B47B1B"
                  : "#0F6A6B";
                const fill = isSelected ? "#0F223A" : "#FFFFFF";
                return (
                  <g
                    key={concept.concept_id}
                    transform={`translate(${x - 80}, ${y - 24})`}
                    className="cursor-pointer"
                    onClick={() => setSelectedCid(concept.concept_id)}
                  >
                    <rect
                      width="160"
                      height="48"
                      rx="8"
                      fill={fill}
                      stroke={border}
                      strokeWidth={isSelected ? 2.6 : 1.6}
                    />
                    <text
                      x="8"
                      y="19"
                      fontSize="10.5"
                      fontWeight="700"
                      fill={isSelected ? "#FFFFFF" : "#0F223A"}
                    >
                      {concept.name.slice(0, 22)}
                    </text>
                    <text
                      x="8"
                      y="35"
                      fontSize="9.5"
                      fontFamily="monospace"
                      fill={isSelected ? "#99F6E4" : "#475569"}
                    >
                      {stat ? `Avg ${stat.avg_mastery_pct}% · ↓${stat.downstream_dependents}` : concept.concept_id.slice(0, 18)}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        </div>

        {/* Node Inspector + Cohort Bottleneck Radar */}
        <div className="space-y-4">
          {selectedConcept && (
            <div className="bg-white border border-[#D8D3C8] rounded-lg p-4 space-y-2 text-xs">
              <div className="text-[11px] font-bold uppercase text-[#5E439C]">Selected Concept Node</div>
              <div className="text-base font-bold text-[#0F223A]">{selectedConcept.name}</div>
              <div className="font-mono text-slate-500">
                {selectedConcept.concept_id} · Diff {selectedConcept.difficulty}/5 · τ={Math.round(selectedConcept.target_mastery * 100)}%
              </div>
              {selectedStat && (
                <div className="grid grid-cols-2 gap-2 pt-2">
                  <div className="p-2 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
                    <div className="text-[10px] text-slate-500">Cohort Avg</div>
                    <div className="text-sm font-bold text-[#0F6A6B]">{selectedStat.avg_mastery_pct}%</div>
                  </div>
                  <div className="p-2 rounded bg-[#FAF8F4] border border-[#D8D3C8]">
                    <div className="text-[10px] text-slate-500">Blocked / Ripple</div>
                    <div className="text-sm font-bold text-[#B84A27]">
                      {selectedStat.blocked_student_count} stu · ↓{selectedStat.downstream_dependents}
                    </div>
                  </div>
                </div>
              )}
              {selectedConcept.learning_objectives && selectedConcept.learning_objectives.length > 0 && (
                <div className="pt-2 space-y-1">
                  <div className="font-semibold text-[#0F223A]">Bloom Objectives</div>
                  {selectedConcept.learning_objectives.map((lo) => (
                    <div key={lo.id} className="text-[11px] text-slate-600">
                      <span className="font-semibold text-[#0F6A6B]">[{lo.bloom_level}]</span> {lo.text}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {analytics && (
            <div className="bg-white border border-[#D8D3C8] rounded-lg p-4 space-y-2.5 text-xs">
              <div className="flex items-center justify-between">
                <h3 className="font-bold text-[#0F223A]">Cohort Bottleneck Radar</h3>
                <span className="text-[10px] font-mono text-slate-500">ClickHouse OLAP Synced</span>
              </div>
              {analytics.top_bottlenecks.map((b) => (
                <button
                  key={b.concept_id}
                  onClick={() => setSelectedCid(b.concept_id)}
                  className="w-full text-left p-2 rounded bg-[#FAF8F4] border border-[#D8D3C8] hover:border-[#0F6A6B] space-y-1"
                >
                  <div className="flex justify-between font-semibold text-[#0F223A]">
                    <span>{b.name}</span>
                    <span className="text-[#B84A27] font-mono">Risk {b.bottleneck_score}</span>
                  </div>
                  <div className="text-[11px] text-slate-600">
                    {b.remediation_rate_pct}% need review · unlocks {b.downstream_dependents} downstream
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Live Rust Cycle-Check Edge Tester */}
      <div className="bg-white border border-[#D8D3C8] rounded-lg p-5 space-y-3">
        <h3 className="font-bold text-[#0F223A] text-sm">Live Rust Cycle-Check Edge Tester</h3>
        <form onSubmit={testEdgeCycle} className="flex flex-wrap items-end gap-3 text-xs">
          <label className="block">
            <span className="font-medium">From Prerequisite</span>
            <select value={fromNode} onChange={(e) => setFromNode(e.target.value)} className="mt-1 p-2 border rounded bg-white">
              {dag.concepts.map((c) => (
                <option key={c.concept_id} value={c.concept_id}>
                  {c.concept_id}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="font-medium">To Target Concept</span>
            <select value={toNode} onChange={(e) => setToNode(e.target.value)} className="mt-1 p-2 border rounded bg-white">
              {dag.concepts.map((c) => (
                <option key={c.concept_id} value={c.concept_id}>
                  {c.concept_id}
                </option>
              ))}
            </select>
          </label>
          <button className="px-4 py-2 rounded bg-[#0F223A] text-white font-semibold hover:bg-[#0F6A6B]">
            Test Edge Acyclicity
          </button>
        </form>
        {checkMsg && <div className="p-2.5 rounded bg-[#FAF8F4] border border-[#D8D3C8] font-mono text-xs">{checkMsg}</div>}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {dag.topics.map((t) => (
          <div key={t.topic_id} className="bg-white border border-[#D8D3C8] rounded-lg p-4 space-y-2">
            <div className="text-xs font-bold uppercase text-[#0F6A6B]">
              Module {t.order} · {t.name}
            </div>
            {dag.concepts
              .filter((c) => c.topic_id === t.topic_id)
              .map((c) => {
                const incoming = dag.prerequisites.filter((e) => e.to === c.concept_id);
                return (
                  <div key={c.concept_id} className="p-2.5 rounded bg-[#FAF8F4] border border-[#D8D3C8] text-xs space-y-1">
                    <div className="font-bold text-[#0F223A]">{c.name}</div>
                    <div className="font-mono text-[11px] text-slate-500">
                      {c.concept_id} · τ={Math.round(c.target_mastery * 100)}%
                    </div>
                    {incoming.length > 0 && (
                      <div className="text-[11px] text-[#B84A27]">
                        Prereqs: {incoming.map((e) => `${e.from} (${e.kind})`).join(", ")}
                      </div>
                    )}
                  </div>
                );
              })}
          </div>
        ))}
      </div>
    </div>
  );
}
