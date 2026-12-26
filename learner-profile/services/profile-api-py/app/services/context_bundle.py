from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import (
    Concept, ConceptMasteryState, LearningEvent, MisconceptionRecord,
    Student, StudentEnrollment, StudentOnboardingResponse,
)
from app.services.cache import cache


async def build_context_bundle(
    db: AsyncSession,
    student_id: str,
    course_id: str,
    view: str = "all",
    trace_id: str = "",
) -> dict | None:
    cache_key = f"ctx:v1:{student_id}:{course_id}:{view}"
    cached = await cache.get_json(cache_key)
    if cached:
        cached["trace_id"] = trace_id or cached.get("trace_id", "")
        cached["cache_hit"] = True
        return cached

    student = await db.get(Student, student_id)
    if not student:
        return None

    ob = (
        await db.execute(
            select(StudentOnboardingResponse).where(
                StudentOnboardingResponse.student_id == student_id,
                StudentOnboardingResponse.course_id == course_id,
            )
        )
    ).scalar_one_or_none()

    if not ob:
        enr = (
            await db.execute(
                select(StudentEnrollment).where(
                    StudentEnrollment.student_id == student_id,
                )
            )
        ).scalars().first()
        if enr and enr.course_id != course_id:
            course_id = enr.course_id
            ob = (
                await db.execute(
                    select(StudentOnboardingResponse).where(
                        StudentOnboardingResponse.student_id == student_id,
                        StudentOnboardingResponse.course_id == course_id,
                    )
                )
            ).scalar_one_or_none()

    challenging_set = set(ob.challenging_concept_ids if ob else [])
    concepts = {
        c.concept_id: c
        for c in (await db.execute(select(Concept).where(Concept.course_id == course_id))).scalars().all()
    }
    masteries = (
        await db.execute(
            select(ConceptMasteryState).where(
                ConceptMasteryState.student_id == student_id,
                ConceptMasteryState.course_id == course_id,
            )
        )
    ).scalars().all()

    misc_rows = (
        await db.execute(
            select(MisconceptionRecord).where(
                MisconceptionRecord.student_id == student_id,
                MisconceptionRecord.course_id == course_id,
                MisconceptionRecord.status == "ACTIVE",
            )
        )
    ).scalars().all()

    recent_ev_rows = (
        await db.execute(
            select(LearningEvent)
            .where(LearningEvent.student_id == student_id, LearningEvent.course_id == course_id)
            .order_by(LearningEvent.occurred_at.desc())
            .limit(8)
        )
    ).scalars().all()

    mastery_states = []
    for m in masteries:
        c = concepts.get(m.concept_id)
        mastery_states.append(
            {
                "concept_id": m.concept_id,
                "name": c.name if c else m.concept_id,
                "topic_id": c.topic_id if c else "",
                "mastery": round(m.mastery_prob, 4),
                "confidence": round(m.confidence, 4),
                "tier": m.tier,
                "prereq_readiness": round(m.prereq_readiness, 4),
                "prereq_blocked": m.prereq_blocked,
                "blocking_prereq": m.blocking_prereq_id,
                "self_reported_challenging": m.concept_id in challenging_set,
                "evidence_count": m.evidence_count,
            }
        )

    mastery_states.sort(key=lambda x: x["mastery"])
    overall_pct = round(
        (sum(x["mastery"] for x in mastery_states) / len(mastery_states) * 100.0) if mastery_states else 0.0,
        2,
    )

    focus = [
        x["concept_id"]
        for x in mastery_states
        if x["tier"] in ("Needs Remediation", "Developing") or x["self_reported_challenging"]
    ][:4]

    bundle = {
        "trace_id": trace_id,
        "cache_hit": False,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "view": view,
        "student": {
            "student_id": student.student_id,
            "student_id_hash": student.student_id_hash,
            "full_name": student.full_name if view != "analytics" else None,
            "course_id": course_id,
            "programme": student.program,
            "year_of_study": student.year_of_study,
            "semester": student.semester,
            "onboarding": {
                "prior_exposure": ob.prior_exposure,
                "self_rated_understanding": ob.self_rated_understanding,
                "challenging_topics": ob.challenging_concept_ids,
                "primary_objective": ob.primary_objective,
                "target_proficiency": ob.target_proficiency,
                "derived_target_mastery": ob.derived_target_mastery,
                "explanation_preference": ob.explanation_preference,
                "preferred_materials": ob.preferred_materials,
                "tutor_assistance_preference": ob.tutor_assistance_preference,
                "daily_time_commitment": ob.daily_time_commitment,
                "daily_minutes_budget": ob.daily_minutes_budget,
                "diagnostic_completed": ob.diagnostic_completed,
                "baseline_source": ob.baseline_source,
                "self_vs_diagnostic_delta": ob.self_vs_diagnostic_delta,
            }
            if ob
            else None,
        },
        "overall_progress_pct": overall_pct,
        "mastery_states": mastery_states,
        "active_misconceptions": [
            {
                "misconception_id": r.misconception_id,
                "concept_id": r.concept_id,
                "code": r.misconception_code,
                "summary": r.summary,
                "severity": r.severity,
                "occurrences": r.occurrences,
                "is_recurring": r.is_recurring,
                "detected_by": r.detected_by,
            }
            for r in misc_rows
        ],
        "recommended_focus_concepts": focus,
        "recent_history": [
            {
                "event_id": ev.event_id,
                "source_team": ev.source_team,
                "event_type": ev.event_type,
                "modality": ev.modality,
                "score": ev.normalized_score,
                "occurred_at": ev.occurred_at.isoformat(),
                "concepts": [a["concept_id"] for a in ev.concept_attributions],
            }
            for ev in recent_ev_rows
        ],
    }
    await cache.set_json(cache_key, bundle, ttl_sec=60)
    return bundle
