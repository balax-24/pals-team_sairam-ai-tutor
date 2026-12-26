from app.mcp_tools import synthesize_adaptive_study_plan, synthesize_grounded_journey_brief


def test_grounded_journey_brief_cites_exact_ids():
    bundle = {
        "overall_progress_pct": 71.4,
        "student": {"student_id_hash": "hash_042", "course_id": "CS301_WAD"},
        "mastery_states": [
            {"concept_id": "html_forms_inputs", "mastery": 0.92, "tier": "Mastered", "prereq_blocked": False, "blocking_prereq": None},
            {"concept_id": "js_form_validation", "mastery": 0.44, "tier": "Needs Remediation", "prereq_blocked": False, "blocking_prereq": None},
            {"concept_id": "php_input_sanitisation", "mastery": 0.52, "tier": "Developing", "prereq_blocked": True, "blocking_prereq": "js_form_validation"},
        ],
        "recent_history": [{"event_id": "evt_001"}],
    }
    brief = synthesize_grounded_journey_brief(bundle)
    assert brief["student_id_hash"] == "hash_042"
    assert len(brief["bullets"]) == 3
    assert "evt_001" in brief["bullets"][1]
    assert "js_form_validation" in brief["bullets"][2]


def test_adaptive_7_day_study_plan_grounded():
    bundle = {
        "student": {
            "student_id_hash": "hash_042",
            "course_id": "CS301_WAD",
            "onboarding": {
                "explanation_preference": "Step-by-step",
                "tutor_assistance_preference": "Give hints",
                "daily_time_commitment": "1 hour",
                "preferred_materials": ["Interactive exercises"],
            },
        }
    }
    fc = {
        "urgent_review_queue": ["html_forms_inputs"],
        "forecasts": [{"concept_id": "html_forms_inputs", "decayed_mastery_now": 0.68, "review_urgency": "CRITICAL"}],
    }
    sim = {
        "daily_time_minutes": 60,
        "study_queue": [
            {"concept_id": "js_form_validation", "current_mastery": 0.44, "target_mastery": 0.80, "downstream_unlocks": 3, "estimated_minutes": 45}
        ],
    }
    plan = synthesize_adaptive_study_plan(bundle, fc, sim)
    assert len(plan["plan_days"]) == 7
    assert plan["plan_days"][0]["concept_id"] == "html_forms_inputs"
    assert plan["plan_days"][2]["concept_id"] == "js_form_validation"


# ---------------------------------------------------------------- access

import httpx  # noqa: E402
import pytest  # noqa: E402

import app.mcp_tools as tools  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def profile_api(monkeypatch):
    """Stands in for the profile API: records the key it was given, and refuses all but one."""
    seen = []

    def answer(request):
        seen.append(request.headers.get("X-API-Key"))
        if seen[-1] == "good-key":
            return httpx.Response(200, json={"concepts": [{"concept_id": "css", "name": "CSS"}]})
        return httpx.Response(401, json={"detail": "A valid X-API-Key header is required."})

    real = httpx.AsyncClient
    monkeypatch.setattr(tools.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    return seen, real


async def search(real, headers=None, ip="127.0.0.1", host="localhost"):
    async with real(transport=httpx.ASGITransport(app=app, client=(ip, 5000)), base_url=f"http://{host}") as c:
        return await c.post("/mcp/search-concepts", json={"course_id": "CS301_WAD", "query_text": "css"}, headers=headers)


@pytest.mark.asyncio
async def test_agents_pass_the_callers_key_on(profile_api):
    seen, real = profile_api
    assert (await search(real, {"X-API-Key": "good-key"}, ip="10.0.0.9", host="10.0.0.5")).status_code == 200
    refused = await search(real, {"X-API-Key": "wrong"})
    assert refused.status_code == 401 and "X-API-Key" in refused.json()["detail"]
    await search(real)
    assert seen == ["good-key", "wrong", None]  # one caller's key is never reused for the next


@pytest.mark.asyncio
async def test_agents_refuse_other_computers_without_a_key(profile_api):
    seen, real = profile_api
    for path in [r.path for r in app.routes if "POST" in getattr(r, "methods", ())]:
        async with real(transport=httpx.ASGITransport(app=app, client=("10.0.0.9", 5000)), base_url="http://10.0.0.5") as c:
            assert (await c.post(path, json={})).status_code == 401, path
    assert seen == []
