"""Temporal Self-Healing Curriculum Mesh: Phantom Edge Detector, Bridge Synthesis & EM BKT Tuning."""
import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import AiAgentApproval, Concept, ConceptMasteryState, ConceptPrerequisite
from app.services.seed_loader import build_dag_dict
from app.services.telemetry import telemetry


async def run_self_healing_audit(
    db: AsyncSession, course_id: str, trace_id: str, stage_hitl: bool = True
) -> dict:
    dag = await build_dag_dict(db, course_id)
    if not dag:
        return {"error": f"Course {course_id} not found"}

    m_rows = (
        await db.execute(select(ConceptMasteryState).where(ConceptMasteryState.course_id == course_id))
    ).scalars().all()
    by_student: dict[str, dict[str, float]] = {}
    by_concept: dict[str, list[float]] = {}
    for r in m_rows:
        by_student.setdefault(r.student_id, {})[r.concept_id] = r.mastery_prob
        by_concept.setdefault(r.concept_id, []).append(r.mastery_prob)

    phantom_edges = []
    bridge_candidates = []
    for e in dag["prerequisites"]:
        u, v = e["from"], e["to"]
        pass_v_fail_u = 0
        fail_u_total = 0
        pass_u_fail_v = 0
        pass_u_total = 0
        for _, cmap in by_student.items():
            mu = cmap.get(u, 0.25)
            mv = cmap.get(v, 0.25)
            if mu < 0.48:
                fail_u_total += 1
                if mv >= 0.65:
                    pass_v_fail_u += 1
            if mu >= 0.78:
                pass_u_total += 1
                if mv < 0.42:
                    pass_u_fail_v += 1

        if fail_u_total >= 2 and (pass_v_fail_u / fail_u_total) >= 0.50 and e["kind"] == "HARD_PREREQ":
            phantom_edges.append(
                {
                    "from": u,
                    "to": v,
                    "current_kind": e["kind"],
                    "recommended_kind": "SOFT_PREREQ",
                    "bypass_rate": round(pass_v_fail_u / fail_u_total, 3),
                    "reason": f"{pass_v_fail_u}/{fail_u_total} learners passed {v} despite low {u}.",
                }
            )

        if pass_u_total >= 2 and (pass_u_fail_v / pass_u_total) >= 0.40:
            bridge_candidates.append(
                {
                    "from": u,
                    "to": v,
                    "cliff_drop_rate": round(pass_u_fail_v / pass_u_total, 3),
                    "proposed_bridge_id": f"{u}_to_{v}_bridge"[:48],
                    "proposed_bridge_name": f"Bridge Practice: {u} -> {v}"[:72],
                }
            )

    # Empirical EM-inspired BKT parameter calibration deltas
    calibrations = []
    concepts_meta = {c["concept_id"]: c for c in dag["concepts"]}
    for cid, vals in by_concept.items():
        if not vals:
            continue
        emp_mean = sum(vals) / len(vals)
        meta = concepts_meta.get(cid, {})
        cur_p_init = meta.get("p_init", 0.25)
        cur_p_learn = meta.get("p_learn", 0.20)
        suggested_learn = round(max(0.08, min(0.45, cur_p_learn + (emp_mean - 0.55) * 0.08)), 4)
        if abs(suggested_learn - cur_p_learn) >= 0.01:
            calibrations.append(
                {
                    "concept_id": cid,
                    "empirical_cohort_mean": round(emp_mean, 4),
                    "current_p_learn": cur_p_learn,
                    "calibrated_p_learn": suggested_learn,
                    "prior_p_init": cur_p_init,
                }
            )

    staged_approval_id = None
    if stage_hitl and (bridge_candidates or phantom_edges):
        first_topic = dag["topics"][0]["topic_id"] if dag["topics"] else "top_ext"
        proposal: dict = {
            "course_id": course_id,
            "audit_type": "SELF_HEALING_CURRICULUM_EVOLUTION",
            "phantom_edges_detected": phantom_edges[:3],
            "bkt_calibrations": calibrations[:5],
        }
        if bridge_candidates:
            b = bridge_candidates[0]
            proposal["proposed_concept"] = {
                "concept_id": b["proposed_bridge_id"],
                "topic_id": first_topic,
                "name": b["proposed_bridge_name"],
                "difficulty": 3,
                "target_mastery": 0.78,
            }
            proposal["proposed_edge"] = {"from": b["from"], "to": b["proposed_bridge_id"], "weight": 0.80, "kind": "SOFT_PREREQ"}

        wf_id = f"wf_self_heal_{course_id.lower()}_{uuid.uuid4().hex[:8]}"
        row = AiAgentApproval(
            temporal_workflow_id=wf_id,
            agent_name="curriculum_self_healer",
            course_id=course_id,
            trace_id=trace_id,
            confidence_score=0.86,
            proposal_json=proposal,
            tool_calls_json=[
                {"tool": "clickhouse_cohort_scan", "students": len(by_student)},
                {"tool": "em_bkt_calibration", "updates": len(calibrations)},
                {"tool": "temporal_hitl_stage", "status": "PENDING_APPROVAL"},
            ],
            status="PENDING_APPROVAL",
        )
        db.add(row)
        await db.commit()
        staged_approval_id = row.approval_id
        telemetry.emit(
            level="INFO",
            service="profile-api-py",
            trace_id=trace_id,
            course_id=course_id,
            plugin_id="temporal-self-healer-v1",
            event_name="curriculum_self_heal_staged",
            detail=f"Staged {len(phantom_edges)} phantom edges & {len(bridge_candidates)} bridges",
        )

    return {
        "course_id": course_id,
        "students_analyzed": len(by_student),
        "phantom_edges": phantom_edges,
        "bridge_candidates": bridge_candidates,
        "em_calibrations": calibrations[:8],
        "staged_approval_id": staged_approval_id,
    }
