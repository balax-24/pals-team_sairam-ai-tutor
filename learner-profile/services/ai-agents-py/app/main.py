import asyncio
import os
from fastapi import FastAPI
from pydantic import BaseModel
from app.mcp_tools import (
    Team1MCPToolset,
    synthesize_adaptive_study_plan,
    synthesize_grounded_journey_brief,
)

app = FastAPI(title="Team 1 AI Agents & MCP Server", version="0.2.0")
toolset = Team1MCPToolset(profile_api_url=os.getenv("PROFILE_API_URL", "http://localhost:8010"))


class ConceptSearchIn(BaseModel):
    course_id: str
    query_text: str
    top_k: int = 5


class BriefIn(BaseModel):
    student_id: str
    course_id: str = "CS301_WAD"


@app.get("/health")
async def health():
    return {"status": "ok", "service": "ai-agents-py", "hitl_mode": "TEMPORAL_ENFORCED"}


@app.post("/mcp/search-concepts")
async def mcp_search(payload: ConceptSearchIn):
    return {"matches": await toolset.search_course_concepts(payload.course_id, payload.query_text, payload.top_k)}


@app.post("/agents/journey-brief")
async def journey_brief(payload: BriefIn):
    bundle = await toolset.get_student_mastery(payload.student_id, payload.course_id)
    return synthesize_grounded_journey_brief(bundle)


@app.post("/mcp/retention-queue")
async def mcp_retention_queue(payload: BriefIn):
    fc = await toolset.get_retention_forecast(payload.student_id, payload.course_id)
    return {
        "student_id": payload.student_id,
        "course_id": payload.course_id,
        "urgent_review_queue": fc.get("urgent_review_queue", []),
        "forecasts": fc.get("forecasts", []),
    }


@app.post("/agents/study-plan")
async def adaptive_study_plan(payload: BriefIn):
    bundle, fc, sim = await asyncio.gather(
        toolset.get_student_mastery(payload.student_id, payload.course_id),
        toolset.get_retention_forecast(payload.student_id, payload.course_id),
        toolset.simulate_study_path(payload.student_id, payload.course_id),
    )
    return synthesize_adaptive_study_plan(bundle, fc, sim)


@app.post("/agents/moonshot-coach")
async def moonshot_coach(payload: BriefIn):
    bundle, conf, clt, rag = await asyncio.gather(
        toolset.get_student_mastery(payload.student_id, payload.course_id),
        toolset.get_conformal_bounds(payload.student_id, payload.course_id),
        toolset.get_cognitive_load(payload.student_id),
        toolset.get_graph_rag_context(payload.student_id, payload.course_id, "prerequisite blockers and remediation"),
    )
    ambiguous = [b["concept_id"] for b in conf.get("bounds", []) if b["verification_priority"] == "HIGH_BOUNDARY_AMBIGUITY"]
    return {
        "student_id_hash": bundle["student"]["student_id_hash"],
        "course_id": payload.course_id,
        "cognitive_load_index": clt["cognitive_load_index"],
        "recommended_scaffolding_mode": clt["recommended_scaffolding_mode"],
        "conformal_coverage_level": conf["coverage_level"],
        "high_ambiguity_concepts": ambiguous[:4],
        "graph_rag_tokens_used": rag["tokens_used"],
        "top_grounded_concepts": [n["concept_id"] for n in rag["context_nodes"][:4]],
        "coach_directive": (
            f"Use {clt['recommended_scaffolding_mode']} scaffolding (CLT={clt['cognitive_load_index']}); "
            f"probe boundary-uncertain nodes {ambiguous[:2] or ['none']} backed by Graph-RAG ({rag['tokens_used']} tok)."
        ),
    }
