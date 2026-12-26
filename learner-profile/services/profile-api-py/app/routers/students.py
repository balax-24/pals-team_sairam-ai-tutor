import json
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.db import get_db
from app.models import (
    Concept, ConceptMasteryState, Course, LearningEvent, MasterySnapshot,
    Student, StudentEnrollment, StudentOnboardingResponse,
)
from app.schemas import DiagnosticBaselineSubmit, OnboardingSubmit, StudentCreate, StudentPatch, counts_toward_mastery
from app.services.cache import cache
from app.services.context_bundle import build_context_bundle
from app.services.rust_client import (
    DAILY_TIME_MINUTES, TARGET_PROFICIENCY_TAU, compute_onboarding_prior, rust_client,
)
from app.services.seed_loader import _to_rust_dag, build_dag_dict
from app.services.telemetry import hash_student_id, telemetry

router = APIRouter(prefix="/api/v1/students", tags=["Students & Onboarding"])


@router.get("")
async def list_students(course_id: str | None = None, db: AsyncSession = Depends(get_db)):
    students = (await db.execute(select(Student).order_by(Student.student_id))).scalars().all()
    out = []
    for st in students:
        enrs = (await db.execute(select(StudentEnrollment).where(StudentEnrollment.student_id == st.student_id))).scalars().all()
        cids = [e.course_id for e in enrs]
        if course_id and course_id not in cids:
            continue
        target_cid = course_id or (cids[0] if cids else "CS301_WAD")
        m_rows = (
            await db.execute(
                select(ConceptMasteryState).where(
                    ConceptMasteryState.student_id == st.student_id,
                    ConceptMasteryState.course_id == target_cid,
                )
            )
        ).scalars().all()
        pct = round((sum(m.mastery_prob for m in m_rows) / len(m_rows) * 100.0), 1) if m_rows else 0.0
        gaps = sum(1 for m in m_rows if m.tier == "Needs Remediation")
        blocked = sum(1 for m in m_rows if m.prereq_blocked)
        out.append(
            {
                "student_id": st.student_id,
                "full_name": st.full_name,
                "program": st.program,
                "semester": st.semester,
                "courses": cids,
                "primary_course_id": target_cid,
                "archetype": (st.learning_background or {}).get("archetype", "Custom"),
                "overall_progress_pct": pct,
                "gap_count": gaps,
                "blocked_count": blocked,
            }
        )
    return {"students": out, "total": len(out)}


@router.post("", status_code=201)
async def create_student(payload: StudentCreate, db: AsyncSession = Depends(get_db)):
    existing = await db.get(Student, payload.student_id)
    if existing:
        raise HTTPException(status_code=409, detail=f"Student {payload.student_id} already exists")

    st = Student(
        student_id=payload.student_id,
        student_id_hash=hash_student_id(payload.student_id),
        full_name=payload.full_name,
        email=payload.email,
        program=payload.program,
        year_of_study=payload.year_of_study,
        semester=payload.semester,
        learning_background=payload.learning_background,
    )
    db.add(st)
    for cid in payload.course_ids:
        course = await db.get(Course, cid)
        if not course:
            raise HTTPException(status_code=404, detail=f"Course {cid} not found")
        db.add(StudentEnrollment(student_id=payload.student_id, course_id=cid))
        concepts = (await db.execute(select(Concept).where(Concept.course_id == cid))).scalars().all()
        for c in concepts:
            db.add(
                ConceptMasteryState(
                    student_id=payload.student_id,
                    course_id=cid,
                    concept_id=c.concept_id,
                    mastery_prob=c.p_init,
                    confidence=0.20,
                    tier="Developing" if c.p_init >= 0.45 else "Needs Remediation",
                    prereq_readiness=1.0,
                    prereq_blocked=False,
                    evidence_count=0,
                )
            )
    await db.commit()
    return {"student_id": st.student_id, "student_id_hash": st.student_id_hash, "courses": payload.course_ids}


@router.post("/{student_id}/onboarding", status_code=201)
async def submit_onboarding(student_id: str, payload: OnboardingSubmit, request: Request, db: AsyncSession = Depends(get_db)):
    st = await db.get(Student, student_id)
    if not st:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found")
    course = await db.get(Course, payload.course_id)
    if not course:
        raise HTTPException(status_code=404, detail=f"Course {payload.course_id} not found")

    if not await db.get(StudentEnrollment, (student_id, payload.course_id)):
        db.add(StudentEnrollment(student_id=student_id, course_id=payload.course_id))

    ob = (
        await db.execute(
            select(StudentOnboardingResponse).where(
                StudentOnboardingResponse.student_id == student_id,
                StudentOnboardingResponse.course_id == payload.course_id,
            )
        )
    ).scalar_one_or_none()

    tau_student = TARGET_PROFICIENCY_TAU[payload.target_proficiency]
    budget = DAILY_TIME_MINUTES[payload.daily_time_commitment]

    if not ob:
        ob = StudentOnboardingResponse(
            student_id=student_id,
            course_id=payload.course_id,
            prior_exposure=payload.prior_exposure,
            self_rated_understanding=payload.self_rated_understanding,
            challenging_concept_ids=payload.challenging_concept_ids,
            primary_objective=payload.primary_objective,
            target_proficiency=payload.target_proficiency,
            derived_target_mastery=tau_student,
            explanation_preference=payload.explanation_preference,
            preferred_materials=list(payload.preferred_materials),
            tutor_assistance_preference=payload.tutor_assistance_preference,
            daily_time_commitment=payload.daily_time_commitment,
            daily_minutes_budget=budget,
            diagnostic_completed=False,
            baseline_source="SELF_REPORTED",
        )
        db.add(ob)
    else:
        ob.prior_exposure = payload.prior_exposure
        ob.self_rated_understanding = payload.self_rated_understanding
        ob.challenging_concept_ids = payload.challenging_concept_ids
        ob.primary_objective = payload.primary_objective
        ob.target_proficiency = payload.target_proficiency
        ob.derived_target_mastery = tau_student
        ob.explanation_preference = payload.explanation_preference
        ob.preferred_materials = list(payload.preferred_materials)
        ob.tutor_assistance_preference = payload.tutor_assistance_preference
        ob.daily_time_commitment = payload.daily_time_commitment
        ob.daily_minutes_budget = budget

    # Initialize provisional SELF_REPORTED concept priors
    concepts = (await db.execute(select(Concept).where(Concept.course_id == payload.course_id))).scalars().all()
    challenging_set = set(payload.challenging_concept_ids)
    for c in concepts:
        m0 = compute_onboarding_prior(payload.prior_exposure, payload.self_rated_understanding, c.concept_id in challenging_set)
        existing_m = await db.get(ConceptMasteryState, (student_id, payload.course_id, c.concept_id))
        tier = "Developing" if m0 >= 0.45 else "Needs Remediation"
        if not existing_m:
            db.add(
                ConceptMasteryState(
                    student_id=student_id,
                    course_id=payload.course_id,
                    concept_id=c.concept_id,
                    mastery_prob=round(m0, 4),
                    confidence=0.20,
                    tier=tier,
                    prereq_readiness=1.0,
                    prereq_blocked=False,
                    evidence_count=0,
                )
            )
        elif existing_m.evidence_count == 0:
            existing_m.mastery_prob = round(m0, 4)
            existing_m.confidence = 0.20
            existing_m.tier = tier

    await db.commit()
    await cache.invalidate_student_course(student_id, payload.course_id)

    bank_path = Path(settings.datasets_dir) / "cohorts" / "onboarding_diagnostic_bank.json"
    questions = []
    if bank_path.exists():
        bank = json.loads(bank_path.read_text(encoding="utf-8"))
        questions = bank.get(payload.course_id, [])

    trace_id = getattr(request.state, "trace_id", "tr_onboard")
    telemetry.emit(
        level="INFO",
        service="profile-api-py",
        trace_id=trace_id,
        student_id=student_id,
        course_id=payload.course_id,
        event_name="onboarding_submitted",
        detail=f"baseline_source=SELF_REPORTED target_tau={tau_student} budget={budget}m",
    )
    return {
        "onboarding_id": ob.onboarding_id,
        "student_id": student_id,
        "course_id": payload.course_id,
        "baseline_source": ob.baseline_source,
        "derived_target_mastery": tau_student,
        "daily_minutes_budget": budget,
        "next_step": "SHORT_DIAGNOSTIC_REQUIRED",
        "diagnostic_questions": questions,
    }


@router.post("/{student_id}/diagnostic-baseline")
async def submit_diagnostic_baseline(
    student_id: str, payload: DiagnosticBaselineSubmit, request: Request, db: AsyncSession = Depends(get_db)
):
    ob = (
        await db.execute(
            select(StudentOnboardingResponse).where(
                StudentOnboardingResponse.student_id == student_id,
                StudentOnboardingResponse.course_id == payload.course_id,
            )
        )
    ).scalar_one_or_none()
    if not ob:
        raise HTTPException(status_code=404, detail="Onboarding record not found; submit /onboarding first")

    bank_path = Path(settings.datasets_dir) / "cohorts" / "onboarding_diagnostic_bank.json"
    bank = json.loads(bank_path.read_text(encoding="utf-8")).get(payload.course_id, []) if bank_path.exists() else []
    key_map = {q["question_id"]: q for q in bank}

    dag_dict = await build_dag_dict(db, payload.course_id)
    if not dag_dict:
        raise HTTPException(status_code=404, detail=f"Course {payload.course_id} not found")
    rust_dag = _to_rust_dag(dag_dict)

    m_rows = (
        await db.execute(
            select(ConceptMasteryState).where(
                ConceptMasteryState.student_id == student_id,
                ConceptMasteryState.course_id == payload.course_id,
            )
        )
    ).scalars().all()
    cur_states = {
        m.concept_id: {
            "concept_id": m.concept_id,
            "mastery_prob": m.mastery_prob,
            "confidence": m.confidence,
            "last_event_epoch_sec": int(m.last_event_at.timestamp()) if m.last_event_at else 0,
            "evidence_count": m.evidence_count,
            "has_active_misconception": False,
        }
        for m in m_rows
    }

    now = datetime.now(timezone.utc)
    trace_id = getattr(request.state, "trace_id", "tr_diag")
    correct_count = 0
    topic_results = []

    for ans in payload.answers:
        q = key_map.get(ans.question_id)
        is_correct = (ans.selected_index == q["correct_index"]) if q else (ans.selected_index == 1)
        score = 1.0 if is_correct else 0.15
        if is_correct:
            correct_count += 1
        topic_results.append({"concept_id": ans.concept_id, "correct": is_correct, "score": score})

        ev = LearningEvent(
            idempotency_key=f"diag_{student_id}_{payload.course_id}_{ans.question_id}_{int(now.timestamp())}",
            student_id=student_id,
            course_id=payload.course_id,
            source_team="TEAM_1_SAIRAM",
            event_type="ONBOARDING_DIAGNOSTIC",
            modality="onboarding_diagnostic",
            normalized_score=score,
            concept_attributions=[{"concept_id": ans.concept_id, "weight": 1.0}],
            evidence_payload={"question_id": ans.question_id, "selected_index": ans.selected_index, "is_correct": is_correct},
            trace_id=trace_id,
            occurred_at=now,
        )
        db.add(ev)
        res, _ = await rust_client.compute_mastery_update(
            {
                "trace_id": trace_id,
                "student_id_hash": hash_student_id(student_id),
                "dag": rust_dag,
                "current_states": list(cur_states.values()),
                "modality": "onboarding_diagnostic",
                "normalized_score": score,
                "occurred_epoch_sec": int(now.timestamp()),
                "attributions": [{"concept_id": ans.concept_id, "weight": 1.0}],
            }
        )
        for u in res["updated_states"]:
            st = cur_states[u["concept_id"]]
            st["mastery_prob"] = u["mastery_prob"]
            st["confidence"] = max(u["confidence"], 0.55) if u["concept_id"] == ans.concept_id else u["confidence"]
            st["last_event_epoch_sec"] = int(now.timestamp())
            if abs(u["delta_mastery"]) > 0:
                st["evidence_count"] += 1
            st["tier"] = u["tier"]
            st["prereq_readiness"] = u["prereq_readiness"]
            st["prereq_blocked"] = u["prereq_blocked"]
            st["blocking_prereq_id"] = u["blocking_prereq_id"]

    for cid, st in cur_states.items():
        row = await db.get(ConceptMasteryState, (student_id, payload.course_id, cid))
        if row:
            row.mastery_prob = round(st["mastery_prob"], 4)
            row.confidence = round(st["confidence"], 4)
            row.tier = st.get("tier", row.tier)
            row.prereq_readiness = round(st.get("prereq_readiness", 1.0), 4)
            row.prereq_blocked = bool(st.get("prereq_blocked", False))
            row.blocking_prereq_id = st.get("blocking_prereq_id")
            row.evidence_count = st["evidence_count"]
            row.last_event_at = now

    actual_ratio = correct_count / len(payload.answers)
    self_expected = ob.self_rated_understanding / 5.0
    delta = round(actual_ratio - self_expected, 4)

    ob.diagnostic_completed = True
    ob.baseline_source = "DIAGNOSTIC_VERIFIED"
    ob.self_vs_diagnostic_delta = delta
    ob.diagnostic_completed_at = now

    await db.commit()
    await cache.invalidate_student_course(student_id, payload.course_id)
    return {
        "student_id": student_id,
        "course_id": payload.course_id,
        "baseline_source": "DIAGNOSTIC_VERIFIED",
        "score_pct": round(actual_ratio * 100.0, 1),
        "self_vs_diagnostic_delta": delta,
        "topic_results": topic_results,
    }


@router.get("/{student_id}")
async def get_student(student_id: str, course_id: str | None = None, db: AsyncSession = Depends(get_db)):
    st = await db.get(Student, student_id)
    if not st:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found")
    enrs = (await db.execute(select(StudentEnrollment).where(StudentEnrollment.student_id == student_id))).scalars().all()
    target_cid = course_id or (enrs[0].course_id if enrs else "CS301_WAD")
    bundle = await build_context_bundle(db, student_id, target_cid, view="all")
    return bundle


@router.patch("/{student_id}")
async def patch_student(student_id: str, payload: StudentPatch, db: AsyncSession = Depends(get_db)):
    st = await db.get(Student, student_id)
    if not st:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found")
    for k, v in payload.model_dump(exclude_none=True).items():
        setattr(st, k, v)
    await db.commit()
    return {"student_id": student_id, "updated": True}


@router.get("/{student_id}/context-bundle")
async def get_context_bundle(
    student_id: str,
    request: Request,
    course_id: str = Query(default="CS301_WAD"),
    view: str = Query(default="all"),
    db: AsyncSession = Depends(get_db),
):
    trace_id = getattr(request.state, "trace_id", "")
    bundle = await build_context_bundle(db, student_id, course_id, view=view, trace_id=trace_id)
    if not bundle:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found")
    return bundle


@router.get("/{student_id}/history")
async def get_history(student_id: str, course_id: str = Query(default="CS301_WAD"), db: AsyncSession = Depends(get_db)):
    snaps = (
        await db.execute(
            select(MasterySnapshot)
            .where(MasterySnapshot.student_id == student_id, MasterySnapshot.course_id == course_id)
            .order_by(MasterySnapshot.captured_at.asc())
        )
    ).scalars().all()
    return {
        "student_id": student_id,
        "course_id": course_id,
        "snapshots": [
            {
                "snapshot_id": s.snapshot_id,
                "overall_progress_pct": s.overall_progress_pct,
                "concept_scores": s.concept_scores_json,
                "captured_at": s.captured_at.isoformat(),
            }
            for s in snaps
        ],
    }


@router.get("/{student_id}/events")
async def get_student_events(student_id: str, course_id: str | None = None, db: AsyncSession = Depends(get_db)):
    q = select(LearningEvent).where(LearningEvent.student_id == student_id)
    if course_id:
        q = q.where(LearningEvent.course_id == course_id)
    rows = (await db.execute(q.order_by(LearningEvent.occurred_at.desc()))).scalars().all()
    return {
        "student_id": student_id,
        "events": [
            {
                "event_id": r.event_id,
                "source_team": r.source_team,
                "event_type": r.event_type,
                "modality": r.modality,
                "normalized_score": r.normalized_score,
                "concept_attributions": r.concept_attributions,
                "evidence": r.evidence_payload,
                "trace_id": r.trace_id,
                "occurred_at": r.occurred_at.isoformat(),
            }
            for r in rows
        ],
    }


@router.post("/{student_id}/replay")
async def replay_student(
    student_id: str,
    request: Request,
    course_id: str = Query(default="CS301_WAD"),
    until_epoch_sec: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    dag_dict = await build_dag_dict(db, course_id)
    if not dag_dict:
        raise HTTPException(status_code=404, detail=f"Course {course_id} not found")
    ob = (
        await db.execute(
            select(StudentOnboardingResponse).where(
                StudentOnboardingResponse.student_id == student_id,
                StudentOnboardingResponse.course_id == course_id,
            )
        )
    ).scalar_one_or_none()

    rust_dag = _to_rust_dag(dag_dict)
    challenging = set(ob.challenging_concept_ids if ob else [])
    initial_priors = []
    for c in rust_dag["concepts"]:
        m0 = (
            compute_onboarding_prior(ob.prior_exposure, ob.self_rated_understanding, c["concept_id"] in challenging)
            if ob
            else c["p_init"]
        )
        initial_priors.append(
            {
                "concept_id": c["concept_id"],
                "mastery_prob": m0,
                "confidence": 0.25,
                "last_event_epoch_sec": 0,
                "evidence_count": 0,
                "has_active_misconception": False,
            }
        )

    events = (
        await db.execute(
            select(LearningEvent)
            .where(LearningEvent.student_id == student_id, LearningEvent.course_id == course_id)
            .order_by(LearningEvent.occurred_at.asc())
        )
    ).scalars().all()

    hist = [
        {
            "event_id": e.event_id,
            "modality": e.modality,
            "normalized_score": e.normalized_score,
            "occurred_epoch_sec": int(e.occurred_at.timestamp()),
            "attributions": e.concept_attributions,
        }
        for e in events
        if counts_toward_mastery(e.evidence_payload)
    ]
    res = await rust_client.replay_history(
        {
            "trace_id": getattr(request.state, "trace_id", "tr_replay"),
            "student_id_hash": hash_student_id(student_id),
            "dag": rust_dag,
            "initial_priors": initial_priors,
            "events": hist,
            "until_epoch_sec": until_epoch_sec or int(datetime.now(timezone.utc).timestamp()) + 86400,
        }
    )
    return {
        "student_id": student_id,
        "course_id": course_id,
        "events_replayed": len(hist),
        "overall_progress_pct": round(res["overall_progress_pct"], 2),
        "states": res["updated_states"],
        "duration_us": res["duration_us"],
    }


async def _load_student_rust_state(db: AsyncSession, student_id: str, course_id: str) -> tuple[dict, list[dict], StudentOnboardingResponse | None]:
    student = await db.get(Student, student_id)
    if not student:
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found")
    dag_dict = await build_dag_dict(db, course_id)
    if not dag_dict:
        raise HTTPException(status_code=404, detail=f"Course {course_id} not found")
    rust_dag = _to_rust_dag(dag_dict)
    m_rows = {
        m.concept_id: m
        for m in (
            await db.execute(
                select(ConceptMasteryState).where(
                    ConceptMasteryState.student_id == student_id,
                    ConceptMasteryState.course_id == course_id,
                )
            )
        ).scalars().all()
    }
    ob = (
        await db.execute(
            select(StudentOnboardingResponse).where(
                StudentOnboardingResponse.student_id == student_id,
                StudentOnboardingResponse.course_id == course_id,
            )
        )
    ).scalar_one_or_none()
    states = []
    for c in rust_dag["concepts"]:
        m = m_rows.get(c["concept_id"])
        states.append(
            {
                "concept_id": c["concept_id"],
                "mastery_prob": m.mastery_prob if m else c["p_init"],
                "confidence": m.confidence if m else 0.25,
                "last_event_epoch_sec": int(m.last_event_at.timestamp()) if (m and m.last_event_at) else 0,
                "evidence_count": m.evidence_count if m else 0,
                "has_active_misconception": bool(m and m.tier == "Needs Remediation" and m.evidence_count > 0),
            }
        )
    return rust_dag, states, ob


@router.get("/{student_id}/retention-forecast")
async def get_retention_forecast(
    student_id: str,
    request: Request,
    course_id: str = Query(default="CS301_WAD"),
    review_threshold: float = Query(default=0.70, ge=0.30, le=0.90),
    db: AsyncSession = Depends(get_db),
):
    rust_dag, states, _ = await _load_student_rust_state(db, student_id, course_id)
    now_epoch = int(datetime.now(timezone.utc).timestamp())
    res = await rust_client.retention_forecast(
        {
            "trace_id": getattr(request.state, "trace_id", "tr_fc"),
            "dag": rust_dag,
            "current_states": states,
            "now_epoch_sec": now_epoch,
            "review_threshold": review_threshold,
        }
    )
    return {"student_id": student_id, "course_id": course_id, **res}


@router.post("/{student_id}/simulate-path")
async def simulate_student_path(
    student_id: str,
    request: Request,
    body: dict | None = None,
    course_id: str = Query(default="CS301_WAD"),
    db: AsyncSession = Depends(get_db),
):
    body = body or {}
    target_cid = body.get("course_id") or course_id
    rust_dag, states, ob = await _load_student_rust_state(db, student_id, target_cid)
    daily_min = DAILY_TIME_MINUTES.get(ob.daily_time_commitment, 30) if ob else 30
    res = await rust_client.simulate_path(
        {
            "trace_id": getattr(request.state, "trace_id", "tr_sim"),
            "dag": rust_dag,
            "current_states": states,
            "now_epoch_sec": int(datetime.now(timezone.utc).timestamp()),
            "daily_time_minutes": int(body.get("daily_time_minutes") or daily_min),
            "what_if_concept_id": body.get("what_if_concept_id"),
            "what_if_score": float(body.get("what_if_score", 0.90)),
        }
    )
    return {"student_id": student_id, "course_id": target_cid, "daily_time_minutes": daily_min, **res}
