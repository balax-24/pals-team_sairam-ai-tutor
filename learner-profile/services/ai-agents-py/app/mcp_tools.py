"""MCP Tool Server & Temporal HITL Workflow definitions for Team 1."""
import math
import re
from contextvars import ContextVar
from typing import Any
import httpx

# The key of whoever is calling this service. It is passed on, so the profile API decides what they may see.
caller_key: ContextVar[str | None] = ContextVar("caller_key", default=None)


def _client() -> httpx.AsyncClient:
    key = caller_key.get()
    return httpx.AsyncClient(timeout=2.0, headers={"X-API-Key": key} if key else {})


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (na * nb)


def _bow_embed(text: str, concepts: list[dict[str, Any]]) -> list[float]:
    tokens = set(re.findall(r"[a-z0-9_]+", text.lower()))
    vec = []
    for c in concepts:
        c_tokens = set(re.findall(r"[a-z0-9_]+", f"{c['concept_id']} {c['name']} {c.get('description','')}".lower()))
        vec.append(float(len(tokens & c_tokens)))
    return vec


class Team1MCPToolset:
    """Strictly typed MCP toolset preventing raw SQL or unchecked mutations."""

    def __init__(self, profile_api_url: str = "http://localhost:8010") -> None:
        self.profile_api_url = profile_api_url

    async def validate_dag(self, dag_payload: dict[str, Any]) -> dict[str, Any]:
        async with _client() as client:
            r = await client.post(f"{self.profile_api_url}/api/v1/courses/{dag_payload['course_id']}/dag/validate", json=dag_payload)
            r.raise_for_status()
            return r.json()

    async def search_course_concepts(self, course_id: str, query_text: str, top_k: int = 5) -> list[dict[str, Any]]:
        async with _client() as client:
            r = await client.get(f"{self.profile_api_url}/api/v1/courses/{course_id}/dag")
            r.raise_for_status()
            dag = r.json()
        concepts = dag["concepts"]
        q_vec = _bow_embed(query_text, concepts)
        scored = []
        for idx, c in enumerate(concepts):
            c_vec = [1.0 if i == idx else 0.0 for i in range(len(concepts))]
            sim = _cosine(q_vec, c_vec)
            scored.append({"concept_id": c["concept_id"], "name": c["name"], "cosine_sim": round(sim, 4)})
        scored.sort(key=lambda x: x["cosine_sim"], reverse=True)
        return scored[:top_k]

    async def get_student_mastery(self, student_id: str, course_id: str) -> dict[str, Any]:
        async with _client() as client:
            r = await client.get(
                f"{self.profile_api_url}/api/v1/students/{student_id}/context-bundle",
                params={"course_id": course_id, "view": "analytics"},
            )
            r.raise_for_status()
            return r.json()

    async def get_retention_forecast(self, student_id: str, course_id: str) -> dict[str, Any]:
        async with _client() as client:
            r = await client.get(
                f"{self.profile_api_url}/api/v1/students/{student_id}/retention-forecast",
                params={"course_id": course_id},
            )
            r.raise_for_status()
            return r.json()

    async def simulate_study_path(
        self, student_id: str, course_id: str, what_if_concept_id: str | None = None
    ) -> dict[str, Any]:
        async with _client() as client:
            r = await client.post(
                f"{self.profile_api_url}/api/v1/students/{student_id}/simulate-path",
                params={"course_id": course_id},
                json={"course_id": course_id, "what_if_concept_id": what_if_concept_id},
            )
            r.raise_for_status()
            return r.json()

    async def get_conformal_bounds(self, student_id: str, course_id: str) -> dict[str, Any]:
        async with _client() as client:
            r = await client.get(
                f"{self.profile_api_url}/api/v1/students/{student_id}/conformal-bounds",
                params={"course_id": course_id},
            )
            r.raise_for_status()
            return r.json()

    async def get_cognitive_load(self, student_id: str) -> dict[str, Any]:
        async with _client() as client:
            r = await client.post(
                f"{self.profile_api_url}/api/v1/students/{student_id}/cognitive-load",
                json={"local_hour_ist": 19},
            )
            r.raise_for_status()
            return r.json()

    async def get_graph_rag_context(self, student_id: str, course_id: str, query_text: str) -> dict[str, Any]:
        async with _client() as client:
            r = await client.post(
                f"{self.profile_api_url}/api/v1/students/{student_id}/graph-rag-context",
                json={"course_id": course_id, "query_text": query_text, "max_tokens": 700},
            )
            r.raise_for_status()
            return r.json()


def synthesize_adaptive_study_plan(
    bundle: dict[str, Any],
    forecast: dict[str, Any],
    sim_path: dict[str, Any],
) -> dict[str, Any]:
    """Builds a 7-day spaced-repetition + prerequisite-unlock schedule grounded in live Team 1 state."""
    student = bundle["student"]
    ob = student.get("onboarding") or {}
    expl_style = ob.get("explanation_preference", "Step-by-step")
    tutor_style = ob.get("tutor_assistance_preference", "Give hints")
    daily_pace = ob.get("daily_time_commitment", "30 min")
    materials = ", ".join(ob.get("preferred_materials", ["Interactive exercises"]))

    urgent = forecast.get("urgent_review_queue", [])
    queue = sim_path.get("study_queue", [])
    forecast_map = {f["concept_id"]: f for f in forecast.get("forecasts", [])}

    days: list[dict[str, Any]] = []
    for day_idx in range(1, 8):
        if day_idx <= 2 and urgent:
            cid = urgent[(day_idx - 1) % len(urgent)]
            fc = forecast_map.get(cid, {})
            mode = "Spaced-Repetition Retrieval"
            action = (
                f"Review `{cid}` (now {round(fc.get('decayed_mastery_now', 0.5)*100)}%, "
                f"urgency={fc.get('review_urgency', 'DUE_SOON')}) using {expl_style} + {materials}."
            )
            minutes = sim_path.get("daily_time_minutes", 30)
        elif queue:
            step = queue[(day_idx - 1) % len(queue)]
            cid = step["concept_id"]
            mode = "Prerequisite-Ripple Advance" if step["downstream_unlocks"] > 0 else "Mastery Consolidation"
            action = (
                f"Advance `{cid}` ({round(step['current_mastery']*100)}% → {round(step['target_mastery']*100)}%, "
                f"unlocks {step['downstream_unlocks']} downstream concepts) with `{tutor_style}` scaffolding."
            )
            minutes = min(step["estimated_minutes"], max(30, sim_path.get("daily_time_minutes", 30)))
        else:
            cid = "course_capstone"
            mode = "Capstone Synthesis"
            action = "All target thresholds met; run integrative project challenge."
            minutes = sim_path.get("daily_time_minutes", 30)

        days.append(
            {
                "day": day_idx,
                "concept_id": cid,
                "focus_mode": mode,
                "estimated_minutes": minutes,
                "recommendation": action,
            }
        )

    return {
        "student_id_hash": student["student_id_hash"],
        "course_id": student["course_id"],
        "daily_pace": daily_pace,
        "pedagogical_profile": f"{expl_style} · {tutor_style}",
        "urgent_review_count": len(urgent),
        "plan_days": days,
    }


def synthesize_grounded_journey_brief(bundle: dict[str, Any]) -> dict[str, Any]:
    """Generates a zero-hallucination 3-bullet instructor brief citing exact IDs."""
    student = bundle["student"]
    masteries = bundle.get("mastery_states", [])
    gaps = [m for m in masteries if m["tier"] == "Needs Remediation"]
    blocked = [m for m in masteries if m["prereq_blocked"]]
    strengths = [m for m in masteries if m["tier"] in ("Mastered", "Proficient")]
    events = bundle.get("recent_history", [])
    latest_ev = events[0]["event_id"] if events else "none"

    bullets = [
        f"Overall progress is {bundle['overall_progress_pct']}% ({len(strengths)} concepts Proficient/Mastered).",
        (
            f"Priority gap: {gaps[0]['concept_id']} ({round(gaps[0]['mastery']*100)}%, evidence={latest_ev})."
            if gaps
            else "No critical concept gaps detected."
        ),
        (
            f"Prerequisite blocker: {blocked[0]['concept_id']} blocked by {blocked[0]['blocking_prereq']}."
            if blocked
            else "All downstream prerequisite chains are unblocked."
        ),
    ]
    return {
        "student_id_hash": student["student_id_hash"],
        "course_id": student["course_id"],
        "bullets": bullets,
        "cited_event_ids": [e["event_id"] for e in events[:3]],
    }
