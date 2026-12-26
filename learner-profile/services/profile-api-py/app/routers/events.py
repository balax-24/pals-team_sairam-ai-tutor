from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.access import check_source
from app.db import get_db
from app.models import (
    ConceptMasteryState, LearningEvent, MasterySnapshot, MisconceptionRecord,
    PluginRegistry, Student,
)
from app.schemas import LearningEventIn, counts_toward_mastery
from app.services.cache import cache
from app.services.rust_client import rust_client
from app.services.seed_loader import _to_rust_dag, build_dag_dict
from app.services.telemetry import hash_student_id, telemetry

router = APIRouter(prefix="/api/v1/events", tags=["Learning Events & Misconceptions"])


@router.post("", status_code=201)
async def ingest_learning_event(payload: LearningEventIn, request: Request, db: AsyncSession = Depends(get_db)):
    check_source(request, payload.source_team)
    trace_id = getattr(request.state, "trace_id", "tr_evt")

    # 1. Strict Idempotency Check
    existing = (
        await db.execute(select(LearningEvent).where(LearningEvent.idempotency_key == payload.idempotency_key))
    ).scalar_one_or_none()
    if existing:
        return JSONResponse(
            status_code=200,
            content={
                "event_id": existing.event_id,
                "idempotency_replay": True,
                "trace_id": trace_id,
            },
        )

    student = await db.get(Student, payload.student_id)
    if not student:
        raise HTTPException(status_code=404, detail=f"Student {payload.student_id} not found")

    dag_dict = await build_dag_dict(db, payload.course_id)
    if not dag_dict:
        raise HTTPException(status_code=404, detail=f"Course {payload.course_id} not found")
    rust_dag = _to_rust_dag(dag_dict)

    ev_row = LearningEvent(
        idempotency_key=payload.idempotency_key,
        student_id=payload.student_id,
        course_id=payload.course_id,
        source_team=payload.source_team,
        event_type=payload.event_type,
        modality=payload.modality,
        normalized_score=payload.normalized_score,
        concept_attributions=[a.model_dump() for a in payload.concept_attributions],
        evidence_payload=payload.evidence,
        artifact_uri=payload.artifact_uri,
        trace_id=trace_id,
        occurred_at=payload.occurred_at,
    )
    db.add(ev_row)
    await db.flush()

    if payload.event_type == "MISCONCEPTION_DETECTED":
        cid = payload.concept_attributions[0].concept_id
        code = payload.evidence.get("misconception_code", "UNSPECIFIED_GAP")
        misc = (
            await db.execute(
                select(MisconceptionRecord).where(
                    MisconceptionRecord.student_id == payload.student_id,
                    MisconceptionRecord.course_id == payload.course_id,
                    MisconceptionRecord.concept_id == cid,
                    MisconceptionRecord.misconception_code == code,
                    MisconceptionRecord.status == "ACTIVE",
                )
            )
        ).scalar_one_or_none()
        if misc:
            misc.occurrences += 1
            misc.is_recurring = True
            misc.evidence_event_id = ev_row.event_id
        else:
            db.add(
                MisconceptionRecord(
                    student_id=payload.student_id,
                    course_id=payload.course_id,
                    concept_id=cid,
                    misconception_code=code,
                    summary=payload.evidence.get("summary", "Misconception detected"),
                    severity=payload.evidence.get("severity", "HIGH"),
                    occurrences=payload.evidence.get("occurrences", 1),
                    is_recurring=bool(payload.evidence.get("is_recurring", False)),
                    detected_by=payload.source_team,
                    evidence_event_id=ev_row.event_id,
                )
            )

    if not counts_toward_mastery(payload.evidence):
        await db.commit()
        await cache.invalidate_student_course(payload.student_id, payload.course_id)
        return {
            "event_id": ev_row.event_id,
            "idempotency_replay": False,
            "trace_id": trace_id,
            "counted": False,
            "updated_states": [],
        }

    active_miscs = {
        r.concept_id
        for r in (
            await db.execute(
                select(MisconceptionRecord).where(
                    MisconceptionRecord.student_id == payload.student_id,
                    MisconceptionRecord.course_id == payload.course_id,
                    MisconceptionRecord.status == "ACTIVE",
                )
            )
        ).scalars().all()
    }

    m_rows = {
        m.concept_id: m
        for m in (
            await db.execute(
                select(ConceptMasteryState).where(
                    ConceptMasteryState.student_id == payload.student_id,
                    ConceptMasteryState.course_id == payload.course_id,
                )
            )
        ).scalars().all()
    }

    current_states = []
    for c in rust_dag["concepts"]:
        m = m_rows.get(c["concept_id"])
        current_states.append(
            {
                "concept_id": c["concept_id"],
                "mastery_prob": m.mastery_prob if m else c["p_init"],
                "confidence": m.confidence if m else 0.25,
                "last_event_epoch_sec": int(m.last_event_at.timestamp()) if (m and m.last_event_at) else 0,
                "evidence_count": m.evidence_count if m else 0,
                "has_active_misconception": c["concept_id"] in active_miscs,
            }
        )

    plug = await db.get(PluginRegistry, "KnowledgeTracerPlugin")
    active_plugin = "pa-bkt-rust-v1" if (plug and plug.kill_switch_enabled) else (plug.active_plugin_id if plug else "pa-bkt-rust-v1")

    res, used_plugin = await rust_client.compute_mastery_update(
        {
            "trace_id": trace_id,
            "student_id_hash": hash_student_id(payload.student_id),
            "dag": rust_dag,
            "current_states": current_states,
            "modality": payload.modality,
            "normalized_score": payload.normalized_score,
            "occurred_epoch_sec": int(payload.occurred_at.timestamp()),
            "attributions": [a.model_dump() for a in payload.concept_attributions],
        },
        active_plugin=active_plugin,
    )

    for u in res["updated_states"]:
        cid = u["concept_id"]
        row = m_rows.get(cid)
        if not row:
            row = ConceptMasteryState(
                student_id=payload.student_id,
                course_id=payload.course_id,
                concept_id=cid,
                mastery_prob=round(u["mastery_prob"], 4),
                confidence=round(u["confidence"], 4),
                tier=u["tier"],
                evidence_count=0,
            )
            db.add(row)
        row.mastery_prob = round(u["mastery_prob"], 4)
        row.confidence = round(u["confidence"], 4)
        row.tier = u["tier"]
        row.prereq_readiness = round(u["prereq_readiness"], 4)
        row.prereq_blocked = bool(u["prereq_blocked"])
        row.blocking_prereq_id = u["blocking_prereq_id"]
        row.tracer_plugin_id = used_plugin
        if abs(u["delta_mastery"]) > 0:
            row.evidence_count = (row.evidence_count or 0) + 1
            row.last_event_id = ev_row.event_id
            row.last_event_at = payload.occurred_at

    db.add(
        MasterySnapshot(
            student_id=payload.student_id,
            course_id=payload.course_id,
            trigger_event_id=ev_row.event_id,
            overall_progress_pct=round(res["overall_progress_pct"], 2),
            concept_scores_json={u["concept_id"]: round(u["mastery_prob"], 4) for u in res["updated_states"]},
            captured_at=payload.occurred_at,
        )
    )
    await db.commit()
    await cache.invalidate_student_course(payload.student_id, payload.course_id)

    telemetry.emit(
        level="INFO",
        service="knowledge-engine-rs",
        trace_id=trace_id,
        student_id=payload.student_id,
        course_id=payload.course_id,
        plugin_id=used_plugin,
        event_name="mastery_updated",
        duration_us=res["duration_us"],
        detail=f"source={payload.source_team} modality={payload.modality} overall={res['overall_progress_pct']:.1f}%",
    )

    return {
        "event_id": ev_row.event_id,
        "idempotency_replay": False,
        "trace_id": trace_id,
        "counted": True,
        "tracer_plugin_used": used_plugin,
        "overall_progress_pct": round(res["overall_progress_pct"], 2),
        "updated_states": res["updated_states"],
        "duration_us": res["duration_us"],
    }


@router.post("/misconceptions/{misconception_id}/resolve")
async def resolve_misconception(misconception_id: str, db: AsyncSession = Depends(get_db)):
    row = await db.get(MisconceptionRecord, misconception_id)
    if not row:
        raise HTTPException(status_code=404, detail="Misconception record not found")
    row.status = "RESOLVED"
    row.resolved_at = datetime.now(timezone.utc)
    await db.commit()
    await cache.invalidate_student_course(row.student_id, row.course_id)
    return {"misconception_id": misconception_id, "status": "RESOLVED"}
