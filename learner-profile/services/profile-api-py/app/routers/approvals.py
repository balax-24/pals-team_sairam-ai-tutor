from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import get_db
from app.models import AiAgentApproval, Concept, ConceptPrerequisite
from app.schemas import ApprovalDecisionIn
from app.services.cache import cache
from app.services.rust_client import rust_client
from app.services.seed_loader import _to_rust_dag, build_dag_dict
from app.services.telemetry import telemetry

router = APIRouter(prefix="/api/v1/agents/approvals", tags=["Temporal HITL AI Oversight"])


@router.get("")
async def list_approvals(status: str | None = None, db: AsyncSession = Depends(get_db)):
    q = select(AiAgentApproval).order_by(AiAgentApproval.created_at.desc())
    if status:
        q = q.where(AiAgentApproval.status == status)
    rows = (await db.execute(q)).scalars().all()
    return {
        "approvals": [
            {
                "approval_id": r.approval_id,
                "temporal_workflow_id": r.temporal_workflow_id,
                "agent_name": r.agent_name,
                "course_id": r.course_id,
                "trace_id": r.trace_id,
                "confidence_score": r.confidence_score,
                "proposal": r.proposal_json,
                "tool_calls": r.tool_calls_json,
                "status": r.status,
                "reviewer_id": r.reviewer_id,
                "reviewer_notes": r.reviewer_notes,
                "created_at": r.created_at.isoformat(),
                "decided_at": r.decided_at.isoformat() if r.decided_at else None,
            }
            for r in rows
        ]
    }


@router.post("/{approval_id}/approve")
async def approve_proposal(approval_id: str, payload: ApprovalDecisionIn, request: Request, db: AsyncSession = Depends(get_db)):
    row = await db.get(AiAgentApproval, approval_id)
    if not row:
        raise HTTPException(status_code=404, detail="Approval proposal not found")
    if row.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Proposal already finalized with status {row.status}")

    proposal = payload.edited_proposal or row.proposal_json
    cid = proposal.get("course_id") or row.course_id
    concepts_to_add = proposal.get("proposed_concepts") or (
        [proposal["proposed_concept"]] if proposal.get("proposed_concept") else []
    )
    edges_to_add = proposal.get("proposed_edges") or (
        [proposal["proposed_edge"]] if proposal.get("proposed_edge") else []
    )

    if cid and concepts_to_add:
        existing_dag = await build_dag_dict(db, cid)
        if existing_dag:
            rust_dag = _to_rust_dag(existing_dag)
            for pc in concepts_to_add:
                if not any(c["concept_id"] == pc["concept_id"] for c in rust_dag["concepts"]):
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
            for pe in edges_to_add:
                rust_dag["edges"].append(
                    {
                        "from_concept_id": pe["from"],
                        "to_concept_id": pe["to"],
                        "weight": pe.get("weight", 0.80),
                        "kind": pe.get("kind", "HARD_PREREQ"),
                    }
                )
            val = await rust_client.validate_dag(rust_dag, trace_id=row.trace_id)
            if not val["is_valid"]:
                raise HTTPException(status_code=422, detail=f"Approved DAG fails cycle check: {val['cycle_nodes']}")

        for pc in concepts_to_add:
            if not await db.get(Concept, pc["concept_id"]):
                db.add(
                    Concept(
                        concept_id=pc["concept_id"],
                        course_id=cid,
                        topic_id=pc["topic_id"],
                        name=pc["name"],
                        difficulty=pc.get("difficulty", 3),
                        target_mastery=pc.get("target_mastery", 0.80),
                    )
                )
                await db.flush()
        for pe in edges_to_add:
            if not await db.get(ConceptPrerequisite, (cid, pe["from"], pe["to"])):
                db.add(
                    ConceptPrerequisite(
                        course_id=cid,
                        from_concept_id=pe["from"],
                        to_concept_id=pe["to"],
                        weight=pe.get("weight", 0.80),
                        kind=pe.get("kind", "HARD_PREREQ"),
                    )
                )

    row.status = "EDITED_APPROVED" if payload.edited_proposal else "APPROVED"
    row.reviewer_id = payload.reviewer_id
    row.reviewer_notes = payload.reviewer_notes
    row.decided_at = datetime.now(timezone.utc)
    await db.commit()
    await cache.clear()

    telemetry.emit(
        level="INFO",
        service="ai-agents-py",
        trace_id=getattr(request.state, "trace_id", row.trace_id),
        course_id=cid or "",
        plugin_id="deepagents-syllabus-vlm",
        event_name="temporal_hitl_approved",
        detail=f"Workflow {row.temporal_workflow_id} approved by {payload.reviewer_id}",
    )
    return {"approval_id": approval_id, "status": row.status, "temporal_workflow_id": row.temporal_workflow_id}


@router.post("/{approval_id}/reject")
async def reject_proposal(approval_id: str, payload: ApprovalDecisionIn, request: Request, db: AsyncSession = Depends(get_db)):
    row = await db.get(AiAgentApproval, approval_id)
    if not row:
        raise HTTPException(status_code=404, detail="Approval proposal not found")
    if row.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Proposal already finalized with status {row.status}")

    row.status = "REJECTED"
    row.reviewer_id = payload.reviewer_id
    row.reviewer_notes = payload.reviewer_notes
    row.decided_at = datetime.now(timezone.utc)
    await db.commit()
    telemetry.emit(
        level="INFO",
        service="ai-agents-py",
        trace_id=getattr(request.state, "trace_id", row.trace_id),
        course_id=row.course_id or "",
        plugin_id="deepagents-syllabus-vlm",
        event_name="temporal_hitl_rejected",
        detail=f"Workflow {row.temporal_workflow_id} rejected: {payload.reviewer_notes}",
    )
    return {"approval_id": approval_id, "status": "REJECTED"}
