import re
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.db import get_db
from app.models import AiAgentApproval, Concept, ConceptMasteryState, ConceptPrerequisite, Course, Topic
from app.schemas import CourseCreate, CourseDagPayload
from app.services.rust_client import rust_client
from app.services.seed_loader import _to_rust_dag, build_dag_dict, upsert_course_dag
from app.services.telemetry import hash_student_id, telemetry

router = APIRouter(prefix="/api/v1/courses", tags=["Courses & Knowledge DAG"])


def _dag_payload_to_rust(payload: CourseDagPayload, trace_id: str) -> dict:
    return {
        "trace_id": trace_id,
        "course_id": payload.course_id,
        "concepts": [
            {
                "concept_id": c.concept_id,
                "target_mastery": c.target_mastery,
                "decay_lambda": c.decay_lambda,
                "p_init": c.p_init,
                "p_learn": c.p_learn,
                "p_slip": c.p_slip,
                "p_guess": c.p_guess,
            }
            for c in payload.concepts
        ],
        "edges": [
            {
                "from_concept_id": e.from_concept,
                "to_concept_id": e.to_concept,
                "weight": e.weight,
                "kind": e.kind,
            }
            for e in payload.prerequisites
        ],
    }


@router.get("")
async def list_courses(db: AsyncSession = Depends(get_db)):
    courses = (await db.execute(select(Course).order_by(Course.course_id))).scalars().all()
    out = []
    for c in courses:
        concepts = (await db.execute(select(Concept).where(Concept.course_id == c.course_id))).scalars().all()
        edges = (await db.execute(select(ConceptPrerequisite).where(ConceptPrerequisite.course_id == c.course_id))).scalars().all()
        out.append(
            {
                "course_id": c.course_id,
                "title": c.title,
                "active_version": c.active_version,
                "concept_count": len(concepts),
                "edge_count": len(edges),
            }
        )
    return {"courses": out}


@router.post("", status_code=201)
async def create_course(payload: CourseCreate, db: AsyncSession = Depends(get_db)):
    if await db.get(Course, payload.course_id):
        raise HTTPException(status_code=409, detail=f"Course {payload.course_id} already exists")
    db.add(Course(course_id=payload.course_id, title=payload.title, description=payload.description))
    await db.commit()
    return {"course_id": payload.course_id, "title": payload.title}


@router.get("/{course_id}/dag")
async def get_course_dag(course_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    dag = await build_dag_dict(db, course_id)
    if not dag:
        raise HTTPException(status_code=404, detail=f"Course {course_id} not found")
    trace_id = getattr(request.state, "trace_id", "tr_dag")
    val = await rust_client.validate_dag(
        {
            "trace_id": trace_id,
            "course_id": course_id,
            "concepts": [
                {
                    "concept_id": c["concept_id"],
                    "target_mastery": c["target_mastery"],
                    "decay_lambda": c["decay_lambda"],
                    "p_init": c["p_init"],
                    "p_learn": c["p_learn"],
                    "p_slip": c["p_slip"],
                    "p_guess": c["p_guess"],
                }
                for c in dag["concepts"]
            ],
            "edges": [
                {"from_concept_id": e["from"], "to_concept_id": e["to"], "weight": e["weight"], "kind": e["kind"]}
                for e in dag["prerequisites"]
            ],
        },
        trace_id=trace_id,
    )
    dag["topological_order"] = val["topological_order"]
    dag["is_valid"] = val["is_valid"]
    return dag


@router.post("/{course_id}/dag/validate")
async def validate_course_dag(course_id: str, payload: CourseDagPayload, request: Request):
    trace_id = getattr(request.state, "trace_id", "tr_val")
    payload.course_id = course_id
    res = await rust_client.validate_dag(_dag_payload_to_rust(payload, trace_id), trace_id=trace_id)
    return res


@router.put("/{course_id}/dag")
async def update_course_dag(course_id: str, payload: CourseDagPayload, request: Request, db: AsyncSession = Depends(get_db)):
    trace_id = getattr(request.state, "trace_id", "tr_dag_put")
    payload.course_id = course_id
    res = await rust_client.validate_dag(_dag_payload_to_rust(payload, trace_id), trace_id=trace_id)
    if not res["is_valid"]:
        return JSONResponse(
            status_code=422,
            content={
                "type": "https://pals-t2i.sairam/errors/dag-cycle-detected",
                "title": "Course Concept DAG Cycle Detected",
                "status": 422,
                "detail": f"Adding edge creates a prerequisite cycle: {' -> '.join(res['cycle_nodes'])}",
                "trace_id": trace_id,
                "cycle_nodes": res["cycle_nodes"],
            },
        )

    await db.execute(delete(ConceptPrerequisite).where(ConceptPrerequisite.course_id == course_id))
    await db.commit()
    await upsert_course_dag(db, payload.model_dump(by_alias=True))
    await db.commit()
    return {"course_id": course_id, "version": payload.version, "is_valid": True, "topological_order": res["topological_order"]}


def _extract_syllabus_concepts(text: str, course_id: str, existing_dag: dict | None, fallback_stem: str) -> tuple[list[dict], list[dict]]:
    """Extract multi-concept module candidates and semantic prerequisite links from syllabus text."""
    first_topic = existing_dag["topics"][0]["topic_id"] if existing_dag and existing_dag["topics"] else "top_ext"
    existing_concepts = existing_dag["concepts"] if existing_dag else []
    existing_ids = {c["concept_id"] for c in existing_concepts}

    candidates: list[str] = []
    for raw_line in text.splitlines():
        line = re.sub(r"^[\s#\-\*\d\.\):]+", "", raw_line).strip()
        if 6 <= len(line) <= 72 and len(line.split()) >= 2:
            if line.lower() not in {c["name"].lower() for c in existing_concepts}:
                candidates.append(line)
        if len(candidates) >= 4:
            break

    if not candidates:
        candidates = [
            f"Module Extension: {fallback_stem}",
            f"Applied Practice: {fallback_stem}",
        ]

    proposed_concepts: list[dict] = []
    proposed_edges: list[dict] = []
    prev_cid = existing_concepts[-1]["concept_id"] if existing_concepts else None

    for idx, title in enumerate(candidates[:4]):
        slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:28] or f"mod_{idx + 1}"
        cid = f"{course_id.lower()}_{slug}"
        if cid in existing_ids or any(c["concept_id"] == cid for c in proposed_concepts):
            cid = f"{cid[:24]}_{idx + 1}"

        # Match best existing concept via token overlap for semantic prerequisite edge
        title_tokens = set(re.findall(r"[a-z0-9]+", title.lower()))
        best_parent = prev_cid
        best_overlap = 0
        for ec in existing_concepts:
            etoks = set(re.findall(r"[a-z0-9]+", f"{ec['concept_id']} {ec['name']}".lower()))
            ov = len(title_tokens & etoks)
            if ov > best_overlap:
                best_overlap = ov
                best_parent = ec["concept_id"]

        proposed_concepts.append(
            {
                "concept_id": cid,
                "topic_id": first_topic,
                "name": title[:80],
                "difficulty": min(5, 2 + idx),
                "target_mastery": 0.80,
            }
        )
        if best_parent and best_parent != cid:
            proposed_edges.append(
                {
                    "from": best_parent,
                    "to": cid,
                    "weight": 0.80 if idx == 0 else 0.75,
                    "kind": "SOFT_PREREQ" if best_overlap == 0 else "HARD_PREREQ",
                }
            )
        prev_cid = cid

    return proposed_concepts, proposed_edges


@router.get("/{course_id}/analytics")
async def get_course_analytics(course_id: str, db: AsyncSession = Depends(get_db)):
    dag = await build_dag_dict(db, course_id)
    if not dag:
        raise HTTPException(status_code=404, detail=f"Course {course_id} not found")

    m_rows = (
        await db.execute(select(ConceptMasteryState).where(ConceptMasteryState.course_id == course_id))
    ).scalars().all()

    children: dict[str, list[str]] = {}
    for e in dag["prerequisites"]:
        children.setdefault(e["from"], []).append(e["to"])

    downstream_map: dict[str, int] = {}
    for c in dag["concepts"]:
        seen: set[str] = set()
        q = deque([c["concept_id"]])
        while q:
            u = q.popleft()
            for v in children.get(u, []):
                if v not in seen:
                    seen.add(v)
                    q.append(v)
        downstream_map[c["concept_id"]] = len(seen)

    by_concept: dict[str, list[ConceptMasteryState]] = {}
    for r in m_rows:
        by_concept.setdefault(r.concept_id, []).append(r)

    olap_rows = []
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    concept_metrics = []
    for c in dag["concepts"]:
        cid = c["concept_id"]
        rows = by_concept.get(cid, [])
        n = len(rows) or 1
        avg_m = sum(r.mastery_prob for r in rows) / n if rows else c["p_init"]
        rem_cnt = sum(1 for r in rows if r.tier in ("Needs Remediation", "Prereq-Locked"))
        blk_cnt = sum(1 for r in rows if r.prereq_blocked)
        down_cnt = downstream_map.get(cid, 0)
        rem_rate = (rem_cnt / n) * 100.0
        bottleneck_score = round((rem_rate * 0.6) + (down_cnt * 12.0) + ((1.0 - avg_m) * 40.0), 1)
        concept_metrics.append(
            {
                "concept_id": cid,
                "name": c["name"],
                "topic_id": c["topic_id"],
                "student_count": len(rows),
                "avg_mastery_pct": round(avg_m * 100.0, 1),
                "remediation_count": rem_cnt,
                "remediation_rate_pct": round(rem_rate, 1),
                "blocked_student_count": blk_cnt,
                "downstream_dependents": down_cnt,
                "bottleneck_score": bottleneck_score,
            }
        )
        for r in rows[:5]:
            olap_rows.append(
                {
                    "captured_at": now_str,
                    "course_id": course_id,
                    "concept_id": cid,
                    "student_id_hash": hash_student_id(r.student_id),
                    "mastery_prob": round(r.mastery_prob, 4),
                    "tier": r.tier,
                    "prereq_blocked": 1 if r.prereq_blocked else 0,
                }
            )

    telemetry.emit_cohort_olap(olap_rows[:60])
    concept_metrics.sort(key=lambda x: x["bottleneck_score"], reverse=True)
    return {
        "course_id": course_id,
        "title": dag["title"],
        "top_bottlenecks": concept_metrics[:5],
        "concepts": concept_metrics,
    }


@router.post("/{course_id}/ingest-syllabus", status_code=202)
async def ingest_syllabus(
    course_id: str,
    request: Request,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    course = await db.get(Course, course_id)
    if not course:
        raise HTTPException(status_code=404, detail=f"Course {course_id} not found")

    raw_bytes = await file.read()
    art_dir = Path(settings.artifacts_dir) / "syllabi" / course_id
    art_dir.mkdir(parents=True, exist_ok=True)
    saved_path = art_dir / (file.filename or "syllabus.txt")
    saved_path.write_bytes(raw_bytes)

    text_preview = raw_bytes.decode("utf-8", errors="ignore")[:3000]
    if (file.filename or "").lower().endswith(".pdf"):
        try:
            from pypdf import PdfReader
            import io
            reader = PdfReader(io.BytesIO(raw_bytes))
            text_preview = "\n".join((p.extract_text() or "") for p in reader.pages[:6])[:3000]
        except Exception:
            pass

    trace_id = getattr(request.state, "trace_id", f"tr_{uuid.uuid4().hex[:10]}")
    existing_dag = await build_dag_dict(db, course_id)
    proposed_concepts, proposed_edges = _extract_syllabus_concepts(
        text_preview, course_id, existing_dag, Path(file.filename or "Uploaded Syllabus").stem
    )

    # Validate proposed additions against existing DAG via Rust petgraph
    val = {"is_valid": True, "cycle_nodes": [], "duration_us": 0}
    if existing_dag:
        rust_dag = _to_rust_dag(existing_dag)
        for pc in proposed_concepts:
            rust_dag["concepts"].append(
                {
                    "concept_id": pc["concept_id"],
                    "target_mastery": pc.get("target_mastery", 0.80),
                    "decay_lambda": 0.018,
                    "p_init": 0.25,
                    "p_learn": 0.20,
                    "p_slip": 0.10,
                    "p_guess": 0.20,
                }
            )
        for pe in proposed_edges:
            rust_dag["edges"].append(
                {
                    "from_concept_id": pe["from"],
                    "to_concept_id": pe["to"],
                    "weight": pe["weight"],
                    "kind": pe["kind"],
                }
            )
        val = await rust_client.validate_dag(rust_dag, trace_id=trace_id)

    candidate_proposal = {
        "course_id": course_id,
        "syllabus_uri": f"s3://syllabi/{course_id}/{saved_path.name}",
        "extracted_preview": text_preview[:400],
        "proposed_concept": proposed_concepts[0],
        "proposed_edge": proposed_edges[0] if proposed_edges else None,
        "proposed_concepts": proposed_concepts,
        "proposed_edges": proposed_edges,
        "dag_validation": {"is_valid": val["is_valid"], "cycle_nodes": val.get("cycle_nodes", [])},
    }

    wf_id = f"wf_syllabus_{course_id.lower()}_{uuid.uuid4().hex[:8]}"
    approval = AiAgentApproval(
        temporal_workflow_id=wf_id,
        agent_name="syllabus_to_dag",
        course_id=course_id,
        trace_id=trace_id,
        confidence_score=0.91 if val["is_valid"] else 0.45,
        proposal_json=candidate_proposal,
        tool_calls_json=[
            {"tool": "minio_archive", "uri": candidate_proposal["syllabus_uri"]},
            {"tool": "extract_concepts", "count": len(proposed_concepts)},
            {"tool": "validate_dag", "is_valid": val["is_valid"]},
            {"tool": "stage_proposal", "status": "PENDING_APPROVAL"},
        ],
        status="PENDING_APPROVAL",
    )
    db.add(approval)
    await db.commit()
    telemetry.emit(
        level="INFO",
        service="ai-agents-py",
        trace_id=trace_id,
        course_id=course_id,
        plugin_id="deepagents-syllabus-vlm",
        event_name="temporal_hitl_paused",
        snapshot_uri=candidate_proposal["syllabus_uri"],
        detail=f"Workflow {wf_id} extracted {len(proposed_concepts)} concepts & {len(proposed_edges)} edges; awaiting human approval",
    )
    return {
        "workflow_id": wf_id,
        "approval_id": approval.approval_id,
        "extracted_concepts": len(proposed_concepts),
        "extracted_edges": len(proposed_edges),
        "status": "PENDING_APPROVAL",
        "trace_id": trace_id,
    }
