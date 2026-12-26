import json
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.models import (
    AiAgentApproval, Concept, ConceptMasteryState, ConceptPrerequisite,
    Course, LearningEvent, MasterySnapshot, MisconceptionRecord, PluginRegistry,
    Student, StudentEnrollment, StudentOnboardingResponse, Topic,
)
from app.services.rust_client import (
    DAILY_TIME_MINUTES, TARGET_PROFICIENCY_TAU, compute_onboarding_prior, rust_client,
)
from app.services.telemetry import hash_student_id


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


async def build_dag_dict(db: AsyncSession, course_id: str) -> dict | None:
    course = await db.get(Course, course_id)
    if not course:
        return None
    topics = (await db.execute(select(Topic).where(Topic.course_id == course_id).order_by(Topic.display_order))).scalars().all()
    concepts = (await db.execute(select(Concept).where(Concept.course_id == course_id))).scalars().all()
    edges = (await db.execute(select(ConceptPrerequisite).where(ConceptPrerequisite.course_id == course_id))).scalars().all()
    return {
        "course_id": course.course_id,
        "title": course.title,
        "version": course.active_version,
        "topics": [{"topic_id": t.topic_id, "name": t.name, "order": t.display_order} for t in topics],
        "concepts": [
            {
                "concept_id": c.concept_id,
                "topic_id": c.topic_id,
                "name": c.name,
                "description": c.description,
                "difficulty": c.difficulty,
                "target_mastery": c.target_mastery,
                "decay_lambda": c.decay_lambda,
                "p_init": c.p_init,
                "p_learn": c.p_learn,
                "p_slip": c.p_slip,
                "p_guess": c.p_guess,
                "learning_objectives": c.learning_objectives or [],
            }
            for c in concepts
        ],
        "prerequisites": [
            {"from": e.from_concept_id, "to": e.to_concept_id, "weight": e.weight, "kind": e.kind}
            for e in edges
        ],
    }


def _to_rust_dag(dag: dict) -> dict:
    return {
        "trace_id": "tr_seed",
        "course_id": dag["course_id"],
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
            {
                "from_concept_id": e["from"],
                "to_concept_id": e["to"],
                "weight": e["weight"],
                "kind": e["kind"],
            }
            for e in dag["prerequisites"]
        ],
    }


async def upsert_course_dag(db: AsyncSession, dag_json: dict) -> None:
    cid = dag_json["course_id"]
    course = await db.get(Course, cid)
    if not course:
        course = Course(course_id=cid, title=dag_json["title"], active_version=dag_json.get("version", "1.0.0"))
        db.add(course)
    else:
        course.title = dag_json["title"]
        course.active_version = dag_json.get("version", "1.0.0")
    await db.flush()

    for t in dag_json["topics"]:
        if not await db.get(Topic, t["topic_id"]):
            db.add(Topic(topic_id=t["topic_id"], course_id=cid, name=t["name"], display_order=t["order"]))

    for c in dag_json["concepts"]:
        existing = await db.get(Concept, c["concept_id"])
        if not existing:
            db.add(
                Concept(
                    concept_id=c["concept_id"],
                    course_id=cid,
                    topic_id=c["topic_id"],
                    dag_version=dag_json.get("version", "1.0.0"),
                    name=c["name"],
                    description=c.get("description", ""),
                    difficulty=c.get("difficulty", 2),
                    target_mastery=c.get("target_mastery", 0.80),
                    decay_lambda=c.get("decay_lambda", 0.018),
                    p_init=c.get("p_init", 0.25),
                    p_learn=c.get("p_learn", 0.20),
                    p_slip=c.get("p_slip", 0.10),
                    p_guess=c.get("p_guess", 0.20),
                    learning_objectives=c.get("learning_objectives", []),
                )
            )
    await db.flush()

    for e in dag_json["prerequisites"]:
        existing_edge = await db.get(ConceptPrerequisite, (cid, e["from"], e["to"]))
        if not existing_edge:
            db.add(
                ConceptPrerequisite(
                    course_id=cid,
                    from_concept_id=e["from"],
                    to_concept_id=e["to"],
                    weight=e["weight"],
                    kind=e["kind"],
                    dag_version=dag_json.get("version", "1.0.0"),
                )
            )
    await db.flush()


async def seed_all_if_empty(db: AsyncSession) -> None:
    # Seed default Plugin Registry slots
    defaults = [
        ("KnowledgeTracerPlugin", "pa-bkt-rust-v1", "pa-bkt-rust-v1"),
        ("SyllabusIngestPlugin", "deepagents-syllabus-vlm", "structured-json-loader"),
        ("EvidenceTaggerPlugin", "hybrid-pgvector-llm", "rule-rubric-mapper"),
        ("ExportContextPlugin", "context-bundle-redis-v1", "context-bundle-db-v1"),
    ]
    for slot, active, fb in defaults:
        if not await db.get(PluginRegistry, slot):
            db.add(PluginRegistry(plugin_slot=slot, active_plugin_id=active, fallback_plugin_id=fb))

    if not await db.get(Course, "CS301_WAD"):
        ds_dir = Path(settings.datasets_dir)
        for fname in ("cs301_web_app_dev.json", "cs302_react_mobile_dev.json"):
            p = ds_dir / "courses" / fname
            if p.exists():
                await upsert_course_dag(db, json.loads(p.read_text(encoding="utf-8")))
        await db.commit()

    if await db.get(Student, "STU-2026-042"):
        return

    ds_dir = Path(settings.datasets_dir)
    # Seed 25 students + onboarding + events
    cohort_path = ds_dir / "cohorts" / "synthetic_25_students.json"
    if not cohort_path.exists():
        return
    cohort = json.loads(cohort_path.read_text(encoding="utf-8"))
    dag_cache: dict[str, dict] = {}
    for cid in ("CS301_WAD", "CS302_RNM"):
        d = await build_dag_dict(db, cid)
        if d:
            dag_cache[cid] = _to_rust_dag(d)

    for stu in cohort["students"]:
        sid = stu["student_id"]
        cid = stu["course_id"]
        db.add(
            Student(
                student_id=sid,
                student_id_hash=hash_student_id(sid),
                full_name=stu["full_name"],
                email=stu["email"],
                program=stu["program"],
                year_of_study=stu["year_of_study"],
                semester=stu["semester"],
                learning_background={"archetype": stu["archetype"]},
            )
        )
        await db.flush()
        db.add(StudentEnrollment(student_id=sid, course_id=cid))

        ob = stu["onboarding"]
        challenging = set(ob.get("challenging_concept_ids", []))
        db.add(
            StudentOnboardingResponse(
                student_id=sid,
                course_id=cid,
                prior_exposure=ob["prior_exposure"],
                self_rated_understanding=ob["self_rated_understanding"],
                challenging_concept_ids=list(challenging),
                primary_objective=ob["primary_objective"],
                target_proficiency=ob["target_proficiency"],
                derived_target_mastery=TARGET_PROFICIENCY_TAU.get(ob["target_proficiency"], 0.80),
                explanation_preference=ob["explanation_preference"],
                preferred_materials=ob["preferred_materials"],
                tutor_assistance_preference=ob["tutor_assistance_preference"],
                daily_time_commitment=ob["daily_time_commitment"],
                daily_minutes_budget=DAILY_TIME_MINUTES.get(ob["daily_time_commitment"], 30),
                diagnostic_completed=True,
                baseline_source="DIAGNOSTIC_VERIFIED",
                self_vs_diagnostic_delta=-0.06 if stu["archetype"] in ("Prerequisite-Blocked", "Retention-Decayed") else 0.04,
                diagnostic_completed_at=datetime.now(timezone.utc),
            )
        )
        await db.flush()

        rust_dag = dag_cache.get(cid)
        if not rust_dag:
            continue

        # Initialize priors from onboarding
        cur_states = {}
        for c in rust_dag["concepts"]:
            m0 = compute_onboarding_prior(ob["prior_exposure"], ob["self_rated_understanding"], c["concept_id"] in challenging)
            cur_states[c["concept_id"]] = {
                "concept_id": c["concept_id"],
                "mastery_prob": m0,
                "confidence": 0.25,
                "last_event_epoch_sec": 0,
                "evidence_count": 0,
                "has_active_misconception": False,
            }

        last_evt_id = None
        last_evt_dt = None
        for ev in stu["events"]:
            dt = _parse_iso(ev["occurred_at"])
            ev_row = LearningEvent(
                idempotency_key=ev["idempotency_key"],
                student_id=sid,
                course_id=cid,
                source_team=ev["source_team"],
                event_type=ev["event_type"],
                modality=ev["modality"],
                normalized_score=ev["normalized_score"],
                concept_attributions=ev["concept_attributions"],
                evidence_payload=ev.get("evidence", {}),
                trace_id="tr_seed_init",
                occurred_at=dt,
            )
            db.add(ev_row)
            await db.flush()
            last_evt_id = ev_row.event_id
            last_evt_dt = dt

            if ev["event_type"] == "MISCONCEPTION_DETECTED":
                attr_cid = ev["concept_attributions"][0]["concept_id"]
                cur_states[attr_cid]["has_active_misconception"] = True
                misc = ev.get("evidence", {})
                db.add(
                    MisconceptionRecord(
                        student_id=sid,
                        course_id=cid,
                        concept_id=attr_cid,
                        misconception_code=misc.get("misconception_code", "GENERIC_GAP"),
                        summary=misc.get("summary", "Detected gap"),
                        severity=misc.get("severity", "HIGH"),
                        occurrences=misc.get("occurrences", 1),
                        is_recurring=misc.get("is_recurring", True),
                        detected_by=ev["source_team"],
                        evidence_event_id=ev_row.event_id,
                    )
                )

            res, _ = await rust_client.compute_mastery_update(
                {
                    "trace_id": "tr_seed_init",
                    "student_id_hash": hash_student_id(sid),
                    "dag": rust_dag,
                    "current_states": list(cur_states.values()),
                    "modality": ev["modality"],
                    "normalized_score": ev["normalized_score"],
                    "occurred_epoch_sec": int(dt.timestamp()),
                    "attributions": ev["concept_attributions"],
                }
            )
            for u in res["updated_states"]:
                st = cur_states[u["concept_id"]]
                st["mastery_prob"] = u["mastery_prob"]
                st["confidence"] = u["confidence"]
                st["last_event_epoch_sec"] = int(dt.timestamp())
                if abs(u["delta_mastery"]) > 0:
                    st["evidence_count"] += 1
                st["tier"] = u["tier"]
                st["prereq_readiness"] = u["prereq_readiness"]
                st["prereq_blocked"] = u["prereq_blocked"]
                st["blocking_prereq_id"] = u["blocking_prereq_id"]

            db.add(
                MasterySnapshot(
                    student_id=sid,
                    course_id=cid,
                    trigger_event_id=ev_row.event_id,
                    overall_progress_pct=round(res["overall_progress_pct"], 2),
                    concept_scores_json={u["concept_id"]: round(u["mastery_prob"], 4) for u in res["updated_states"]},
                    captured_at=dt,
                )
            )

        for cid_k, st in cur_states.items():
            db.add(
                ConceptMasteryState(
                    student_id=sid,
                    course_id=cid,
                    concept_id=cid_k,
                    mastery_prob=round(st["mastery_prob"], 4),
                    confidence=round(st["confidence"], 4),
                    tier=st.get("tier", "Developing"),
                    prereq_readiness=round(st.get("prereq_readiness", 1.0), 4),
                    prereq_blocked=bool(st.get("prereq_blocked", False)),
                    blocking_prereq_id=st.get("blocking_prereq_id"),
                    evidence_count=st["evidence_count"],
                    last_event_id=last_evt_id,
                    last_event_at=last_evt_dt,
                )
            )

    # Seed one pending Temporal HITL approval item for immediate Oversight UI demo
    db.add(
        AiAgentApproval(
            temporal_workflow_id="wf_syllabus_cs301_v1_1_demo",
            agent_name="syllabus_to_dag",
            course_id="CS301_WAD",
            trace_id="tr_seed_hitl_001",
            confidence_score=0.91,
            proposal_json={
                "course_id": "CS301_WAD",
                "proposed_concept": {
                    "concept_id": "php_pdo_transactions",
                    "topic_id": "top_php",
                    "name": "PHP PDO Atomic Transactions",
                    "difficulty": 4,
                    "target_mastery": 0.85,
                },
                "proposed_edge": {
                    "from": "mysql_prepared_queries",
                    "to": "php_pdo_transactions",
                    "weight": 0.85,
                    "kind": "HARD_PREREQ",
                },
                "dag_validation": {"is_valid": True, "cycle_nodes": []},
            },
            tool_calls_json=[
                {"tool": "validate_dag", "status": "PASSED", "duration_us": 180},
                {"tool": "stage_proposal", "status": "PENDING_APPROVAL"},
            ],
            status="PENDING_APPROVAL",
        )
    )
    await db.commit()
