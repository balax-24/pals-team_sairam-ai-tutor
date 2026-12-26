import asyncio
import ipaddress
import os
import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Security
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
from app.mcp_tools import (
    Team1MCPToolset,
    caller_key,
    synthesize_adaptive_study_plan,
    synthesize_grounded_journey_brief,
)

app = FastAPI(title="Team 1 AI Agents & MCP Server", version="0.2.0")
toolset = Team1MCPToolset(profile_api_url=os.getenv("PROFILE_API_URL", "http://localhost:8010"))



async def pass_key_on(request: Request, key: str | None = Security(APIKeyHeader(name="X-API-Key", auto_error=False))):
    """The profile API checks the key. Without one, only this computer may call, because the profile API would
    otherwise see the request as coming from here."""
    if not key and not _is_this_computer(request):
        raise HTTPException(401, "An X-API-Key header is required.")
    caller_key.set(key)


def _is_this_computer(request: Request) -> bool:
    if request.url.hostname not in ("localhost", "127.0.0.1", "::1") or not request.client:
        return False
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        return False


@app.exception_handler(httpx.HTTPStatusError)
async def profile_api_refused(_request: Request, exc: httpx.HTTPStatusError):
    status = exc.response.status_code
    if status in (401, 403, 404):
        return JSONResponse(exc.response.json(), status_code=status)
    return JSONResponse({"detail": "The profile API could not answer."}, status_code=502)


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


@app.post("/mcp/search-concepts", dependencies=[Depends(pass_key_on)])
async def mcp_search(payload: ConceptSearchIn):
    return {"matches": await toolset.search_course_concepts(payload.course_id, payload.query_text, payload.top_k)}


@app.post("/agents/journey-brief", dependencies=[Depends(pass_key_on)])
async def journey_brief(payload: BriefIn):
    bundle = await toolset.get_student_mastery(payload.student_id, payload.course_id)
    return synthesize_grounded_journey_brief(bundle)


@app.post("/mcp/retention-queue", dependencies=[Depends(pass_key_on)])
async def mcp_retention_queue(payload: BriefIn):
    fc = await toolset.get_retention_forecast(payload.student_id, payload.course_id)
    return {
        "student_id": payload.student_id,
        "course_id": payload.course_id,
        "urgent_review_queue": fc.get("urgent_review_queue", []),
        "forecasts": fc.get("forecasts", []),
    }


@app.post("/agents/study-plan", dependencies=[Depends(pass_key_on)])
async def adaptive_study_plan(payload: BriefIn):
    bundle, fc, sim = await asyncio.gather(
        toolset.get_student_mastery(payload.student_id, payload.course_id),
        toolset.get_retention_forecast(payload.student_id, payload.course_id),
        toolset.simulate_study_path(payload.student_id, payload.course_id),
    )
    return synthesize_adaptive_study_plan(bundle, fc, sim)


@app.post("/agents/moonshot-coach", dependencies=[Depends(pass_key_on)])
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
