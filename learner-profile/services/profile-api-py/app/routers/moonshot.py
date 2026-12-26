"""Horizon 1-4 Futuristic Moonshot Router: Causal, BOED, Hypergraph, DKT, Conformal, AST, Twins, Self-Heal, Graph-RAG, ZKP, CLT, DP-Federated, CRDT Sync."""
import json
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.db import get_db
from app.models import LearningEvent, Student, StudentOnboardingResponse
from app.routers.events import ingest_learning_event
from app.routers.students import _load_student_rust_state
from app.schemas import ConceptAttributionIn, LearningEventIn, counts_toward_mastery
from app.services.federated_dp import federated_coordinator
from app.services.graph_rag import build_graph_rag_context
from app.services.hypergraph import HYPEREDGES, compute_hypergraph_transfer
from app.services.moonshot_fallbacks import (
    call_rust_post, fallback_ast, fallback_boed, fallback_causal_cf,
    fallback_clt, fallback_conformal, fallback_dkt, fallback_twin_sim,
    fallback_zkp_generate, fallback_zkp_verify,
)
from app.services.rust_client import compute_onboarding_prior
from app.services.seed_loader import _to_rust_dag, build_dag_dict
from app.services.self_healing import run_self_healing_audit
from app.services.telemetry import hash_student_id, telemetry

router = APIRouter(tags=["Horizon 1-4 Moonshot AI & Cognitive Engine"])


class CausalIn(BaseModel):
    course_id: str = "CS301_WAD"
    do_concept_id: str
    do_mastery: float = Field(default=0.90, ge=0.05, le=0.99)


class BoedStepIn(BaseModel):
    course_id: str = "CS301_WAD"
    observations: list[dict] = Field(default_factory=list)


class DktInferIn(BaseModel):
    course_id: str = "CS301_WAD"
    target_concept_id: str
    observed_score: float = Field(default=0.85, ge=0.0, le=1.0)


class CodeSubmissionIn(BaseModel):
    student_id: str = "STU-2026-042"
    course_id: str = "CS301_WAD"
    language: str = "php"
    code: str
    commit_as_event: bool = False


class TwinStressIn(BaseModel):
    num_twins: int = Field(default=10000, ge=100, le=25000)
    weeks: int = Field(default=16, ge=4, le=24)
    daily_time_minutes: int = Field(default=45, ge=15, le=180)


class GraphRagIn(BaseModel):
    course_id: str = "CS301_WAD"
    query_text: str
    max_tokens: int = Field(default=900, ge=150, le=4000)


class ZkpRequestIn(BaseModel):
    course_id: str = "CS301_WAD"
    claimed_concepts: list[str] | None = None
    threshold: float = Field(default=0.60, ge=0.30, le=0.95)
    min_events: int = Field(default=1, ge=0, le=20)


class CltEstimateIn(BaseModel):
    prev_cognitive_load: float = 0.35
    prev_persistence: float = 0.70
    local_hour_ist: int = 19
    signals: list[dict] = Field(default_factory=list)


class HypergraphTransferIn(BaseModel):
    student_id: str = "STU-2026-042"
    apply_transfer: bool = False


class FederatedContribIn(BaseModel):
    campus_id: str = "SAIRAM_NODE_01"
    concept_deltas: dict[str, float]
    sample_count: int = Field(default=25, ge=1)
    epsilon: float = Field(default=1.2, ge=0.2, le=5.0)


class CrdtSyncIn(BaseModel):
    events: list[LearningEventIn]


@router.post("/api/v1/students/{student_id}/causal-counterfactual")
async def causal_counterfactual(student_id: str, payload: CausalIn, request: Request, db: AsyncSession = Depends(get_db)):
    rust_dag, _, ob = await _load_student_rust_state(db, student_id, payload.course_id)
    challenging = set(ob.challenging_concept_ids if ob else [])
    priors = [
        {
            "concept_id": c["concept_id"],
            "mastery_prob": compute_onboarding_prior(ob.prior_exposure, ob.self_rated_understanding, c["concept_id"] in challenging) if ob else c["p_init"],
            "confidence": 0.25,
            "last_event_epoch_sec": 0,
            "evidence_count": 0,
            "has_active_misconception": False,
        }
        for c in rust_dag["concepts"]
    ]
    ev_rows = (
        await db.execute(
            select(LearningEvent)
            .where(LearningEvent.student_id == student_id, LearningEvent.course_id == payload.course_id)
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
        for e in ev_rows
        if counts_toward_mastery(e.evidence_payload)
    ]
    req_body = {
        "trace_id": getattr(request.state, "trace_id", "tr_cf"),
        "student_id_hash": hash_student_id(student_id),
        "dag": rust_dag,
        "initial_priors": priors,
        "events": hist,
        "do_concept_id": payload.do_concept_id,
        "do_mastery": payload.do_mastery,
    }
    res = await call_rust_post("/v1/causal/counterfactual", req_body) or fallback_causal_cf(req_body)
    return {"student_id": student_id, "course_id": payload.course_id, **res}


@router.post("/api/v1/students/{student_id}/adaptive-diagnostic/next")
async def boed_next_probe(student_id: str, payload: BoedStepIn, db: AsyncSession = Depends(get_db)):
    rust_dag, states, _ = await _load_student_rust_state(db, student_id, payload.course_id)
    dag_full = await build_dag_dict(db, payload.course_id)
    cands = [
        {"question_id": f"probe_{c['concept_id']}", "concept_id": c["concept_id"], "p_guess": c["p_guess"], "p_slip": c["p_slip"]}
        for c in dag_full["concepts"]
    ]
    req_body = {"dag": rust_dag, "current_states": states, "observations": payload.observations, "candidate_questions": cands}
    res = await call_rust_post("/v1/boed/next-probe", req_body) or fallback_boed(req_body)
    return {"student_id": student_id, "course_id": payload.course_id, **res}


@router.post("/api/v1/students/{student_id}/dkt-disentangle")
async def dkt_disentangle(student_id: str, payload: DktInferIn, db: AsyncSession = Depends(get_db)):
    rust_dag, states, _ = await _load_student_rust_state(db, student_id, payload.course_id)
    ev_rows = (
        await db.execute(
            select(LearningEvent)
            .where(LearningEvent.student_id == student_id, LearningEvent.course_id == payload.course_id)
            .order_by(LearningEvent.occurred_at.desc())
            .limit(8)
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
        for e in reversed(ev_rows)
    ]
    req_body = {
        "dag": rust_dag,
        "current_states": states,
        "recent_events": hist,
        "target_concept_id": payload.target_concept_id,
        "observed_score": payload.observed_score,
    }
    res = await call_rust_post("/v1/dkt/infer", req_body) or fallback_dkt(req_body)
    return {"student_id": student_id, "course_id": payload.course_id, **res}


@router.get("/api/v1/students/{student_id}/conformal-bounds")
async def conformal_bounds(
    student_id: str, course_id: str = Query(default="CS301_WAD"), alpha: float = Query(default=0.10, ge=0.01, le=0.40), db: AsyncSession = Depends(get_db)
):
    rust_dag, states, _ = await _load_student_rust_state(db, student_id, course_id)
    req_body = {"dag": rust_dag, "current_states": states, "calibration_residuals": [], "alpha": alpha, "prereq_gate_threshold": 0.60}
    res = await call_rust_post("/v1/conformal/bounds", req_body) or fallback_conformal(req_body)
    return {"student_id": student_id, "course_id": course_id, **res}


@router.post("/api/v1/events/code-submission")
async def analyze_and_ingest_code(payload: CodeSubmissionIn, request: Request, db: AsyncSession = Depends(get_db)):
    req_body = {"language": payload.language, "code": payload.code, "course_id": payload.course_id}
    ast_res = await call_rust_post("/v1/ast/analyze", req_body) or fallback_ast(req_body)
    ingested = None
    if payload.commit_as_event and ast_res.get("concept_attributions"):
        has_misc = any(f["kind"] == "MISCONCEPTION" for f in ast_res.get("findings", []))
        ev_in = LearningEventIn(
            idempotency_key=f"ast_{uuid.uuid4().hex[:12]}",
            student_id=payload.student_id,
            course_id=payload.course_id,
            source_team="TEAM_1_SAIRAM",
            event_type="MISCONCEPTION_DETECTED" if has_misc else "LAB_CODE_ANALYZED",
            modality="lab",
            occurred_at=datetime.now(timezone.utc),
            normalized_score=ast_res["normalized_score"],
            concept_attributions=[ConceptAttributionIn(**a) for a in ast_res["concept_attributions"]],
            evidence={
                "ast_findings": ast_res["findings"],
                "misconception_code": ast_res["findings"][0]["signature"] if has_misc else "",
                "summary": ast_res["findings"][0]["message"] if ast_res["findings"] else "AST code check",
            },
        )
        ingested = await ingest_learning_event(ev_in, request, db)
    return {"ast_analysis": ast_res, "event_ingested": bool(payload.commit_as_event), "ingest_result": ingested if isinstance(ingested, dict) else None}


@router.post("/api/v1/courses/{course_id}/twin-stress-test")
async def twin_stress_test(course_id: str, payload: TwinStressIn, db: AsyncSession = Depends(get_db)):
    dag = await build_dag_dict(db, course_id)
    if not dag:
        raise HTTPException(status_code=404, detail=f"Course {course_id} not found")
    req_body = {
        "dag": _to_rust_dag(dag),
        "num_twins": payload.num_twins,
        "weeks": payload.weeks,
        "daily_time_minutes": payload.daily_time_minutes,
    }
    res = await call_rust_post("/v1/twin-sim/run", req_body, timeout=3.0) or fallback_twin_sim(req_body)
    return {"course_id": course_id, **res}


@router.post("/api/v1/courses/{course_id}/self-heal/audit")
async def self_heal_audit(course_id: str, request: Request, stage_hitl: bool = Query(default=True), db: AsyncSession = Depends(get_db)):
    res = await run_self_healing_audit(db, course_id, getattr(request.state, "trace_id", "tr_heal"), stage_hitl=stage_hitl)
    if "error" in res:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@router.post("/api/v1/students/{student_id}/graph-rag-context")
async def graph_rag_context(student_id: str, payload: GraphRagIn, db: AsyncSession = Depends(get_db)):
    if not await db.get(Student, student_id):
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found")
    res = await build_graph_rag_context(db, student_id, payload.course_id, payload.query_text, payload.max_tokens)
    if "error" in res:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@router.post("/api/v1/students/{student_id}/zkp-passport")
async def issue_zkp_passport(student_id: str, payload: ZkpRequestIn, db: AsyncSession = Depends(get_db)):
    rust_dag, states, _ = await _load_student_rust_state(db, student_id, payload.course_id)
    conf_req = {"dag": rust_dag, "current_states": states, "calibration_residuals": [], "alpha": 0.10, "prereq_gate_threshold": payload.threshold}
    conf = await call_rust_post("/v1/conformal/bounds", conf_req) or fallback_conformal(conf_req)
    bounds_map = {b["concept_id"]: b for b in conf["bounds"]}
    st_map = {s["concept_id"]: s for s in states}

    chosen = payload.claimed_concepts or [
        b["concept_id"] for b in conf["bounds"] if b["lower_bound"] >= payload.threshold and st_map.get(b["concept_id"], {}).get("evidence_count", 0) >= payload.min_events
    ]
    if not chosen:
        chosen = [max(conf["bounds"], key=lambda x: x["lower_bound"])["concept_id"]]

    req_body = {
        "student_id_hash": hash_student_id(student_id),
        "course_id": payload.course_id,
        "claimed_concepts": chosen,
        "concept_lower_bounds": [bounds_map.get(cid, {}).get("lower_bound", 0.2) for cid in chosen],
        "evidence_counts": [st_map.get(cid, {}).get("evidence_count", 0) for cid in chosen],
        "threshold": payload.threshold,
        "min_events": payload.min_events,
        "nonce": uuid.uuid4().hex[:16],
    }
    return await call_rust_post("/v1/zkp/generate", req_body) or fallback_zkp_generate(req_body)


@router.post("/api/v1/zkp/verify")
async def verify_passport(passport: dict):
    res = await call_rust_post("/v1/zkp/verify", passport)
    if res is not None:
        return res
    return {"valid": fallback_zkp_verify(passport), "version": passport.get("version"), "course_id": passport.get("course_id"), "threshold": passport.get("threshold")}


@router.post("/api/v1/students/{student_id}/cognitive-load")
async def estimate_clt(student_id: str, payload: CltEstimateIn, db: AsyncSession = Depends(get_db)):
    if not await db.get(Student, student_id):
        raise HTTPException(status_code=404, detail=f"Student {student_id} not found")
    signals = payload.signals or [
        {"response_time_sec": 42.0, "expected_time_sec": 30.0, "hint_requests": 1, "retry_count": 1, "is_correct": True}
    ]
    req_body = {
        "prev_cognitive_load": payload.prev_cognitive_load,
        "prev_persistence": payload.prev_persistence,
        "local_hour_ist": payload.local_hour_ist,
        "signals": signals,
    }
    res = await call_rust_post("/v1/clt/estimate", req_body) or fallback_clt(req_body)
    return {"student_id": student_id, **res}


@router.get("/api/v1/hypergraph/links")
async def list_hyperedges():
    return {"source_course": "CS301_WAD", "target_course": "CS302_RNM", "hyperedges": HYPEREDGES}


@router.post("/api/v1/hypergraph/transfer")
async def run_hypergraph_transfer(payload: HypergraphTransferIn, db: AsyncSession = Depends(get_db)):
    res = await compute_hypergraph_transfer(db, payload.student_id, apply_transfer=payload.apply_transfer)
    if "error" in res:
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@router.post("/api/v1/events/crdt-sync")
async def crdt_offline_sync(payload: CrdtSyncIn, request: Request, db: AsyncSession = Depends(get_db)):
    results = []
    for ev in payload.events:
        r = await ingest_learning_event(ev, request, db)
        if hasattr(r, "body"):
            results.append(json.loads(r.body.decode("utf-8")))
        else:
            results.append(r)
    return {"synced_count": len(results), "results": results}


@router.post("/api/v1/federated/contribute")
async def federated_contribute(payload: FederatedContribIn):
    round_entry = federated_coordinator.contribute(payload.campus_id, payload.concept_deltas, payload.sample_count, payload.epsilon)
    return {"accepted": round_entry, "global_summary": federated_coordinator.aggregate_global()}


@router.get("/api/v1/federated/global-priors")
async def federated_global():
    return {"rounds": federated_coordinator.rounds, **federated_coordinator.aggregate_global()}
