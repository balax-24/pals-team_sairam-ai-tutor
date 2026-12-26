"""Who can reach the profile API, with and without access keys."""

import re
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.access import PARTNER_ROUTES
from app.config import Settings, settings
from app.main import app
from test_api_integration import api_client  # noqa: F401  (shared fixture)

KEYS = {
    "instructor_api_key": "instructor-key-for-tests-only",
    "partner_kcg_api_key": "kcg-key-for-tests-only-000000",
    "partner_svce_api_key": "svce-key-for-tests-only-00000",
    "tutor_api_key": "tutor-key-for-tests-only-0000",
}
BUNDLE = "/api/v1/students/STU-2026-001/context-bundle?course_id=CS301_WAD"


@pytest.fixture
def keys(api_client, monkeypatch):  # noqa: F811
    for name, value in KEYS.items():
        monkeypatch.setattr(settings, name, value)


def key(name):
    return {"X-API-Key": KEYS[name]}


def routes():
    """Every method and path the API documents."""
    return sorted(
        (method.upper(), path) for path, methods in app.openapi()["paths"].items() for method in methods
    )


def event(source_team, n=0):
    return {
        "idempotency_key": f"access-{source_team}-{n}", "student_id": "STU-2026-001", "course_id": "CS301_WAD",
        "source_team": source_team, "event_type": "CHECK", "modality": "tutor_check",
        "occurred_at": datetime.now(timezone.utc).isoformat(), "normalized_score": 0.9,
        "concept_attributions": [{"concept_id": "css_flexbox_grid", "weight": 1.0}],
    }


# ---------------------------------------------------------------- with keys


@pytest.mark.asyncio
async def test_every_route_except_health_needs_a_key(api_client, keys):  # noqa: F811
    checked = 0
    for method, path in routes():
        url = re.sub(r"\{[^}]+\}", "x", path)
        for headers in ({}, {"X-API-Key": "not-a-real-key-000000000000"}):
            status = (await api_client.request(method, url, headers=headers, json={})).status_code
            if path.startswith("/health"):
                assert status == 200, path
            else:
                assert status == 401, (method, path)
                checked += 1
    assert checked > 60


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["partner_kcg_api_key", "partner_svce_api_key", "tutor_api_key"])
async def test_partners_reach_only_their_routes(api_client, keys, name):  # noqa: F811
    allowed = set()
    for method, path in routes():
        if path.startswith("/health"):
            continue
        r = await api_client.request(method, re.sub(r"\{[^}]+\}", "x", path), headers=key(name), json={})
        assert r.status_code != 401
        if r.status_code != 403:
            allowed.add((method, path))
    assert allowed == PARTNER_ROUTES


@pytest.mark.asyncio
async def test_a_team_can_only_send_results_as_itself(api_client, keys):  # noqa: F811
    async def send(name, team):
        return (await api_client.post("/api/v1/events", headers=key(name), json=event(team, name))).status_code

    assert await send("partner_kcg_api_key", "TEAM_3_KCG") == 201
    assert await send("partner_kcg_api_key", "TEAM_2_SVCE") == 403
    assert await send("partner_svce_api_key", "TEAM_2_SVCE") == 201
    assert await send("partner_svce_api_key", "TEAM_1_SAIRAM") == 403
    assert await send("tutor_api_key", "TEAM_2_SVCE") == 201
    assert await send("instructor_api_key", "PORTAL_UI") == 201


@pytest.mark.asyncio
async def test_instructor_and_partner_reads(api_client, keys):  # noqa: F811
    assert (await api_client.get(BUNDLE, headers=key("partner_kcg_api_key"))).status_code == 200
    assert (await api_client.get("/api/v1/students", headers=key("partner_kcg_api_key"))).status_code == 403
    assert (await api_client.get("/api/v1/students", headers=key("instructor_api_key"))).status_code == 200


@pytest.mark.asyncio
async def test_a_removed_key_stops_working(api_client, keys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "partner_kcg_api_key", "")
    assert (await api_client.get(BUNDLE, headers=key("partner_kcg_api_key"))).status_code == 401
    assert (await api_client.get(BUNDLE, headers={"X-API-Key": ""})).status_code == 401


# ---------------------------------------------------------------- without keys


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "client_ip, host, status",
    [
        ("127.0.0.1", "localhost", 200),
        ("::1", "localhost", 200),
        ("192.168.1.20", "localhost", 401),
        ("192.168.1.20", "192.168.1.5:8010", 401),
        ("127.0.0.1", "tutor.example.com", 401),  # a tunnel or a rebound name
    ],
)
async def test_without_keys_only_this_computer_gets_in(api_client, client_ip, host, status):  # noqa: F811
    async with AsyncClient(transport=ASGITransport(app=app, client=(client_ip, 5000)), base_url=f"http://{host}") as c:
        assert (await c.get(BUNDLE)).status_code == status


@pytest.mark.asyncio
async def test_a_key_is_refused_when_none_are_set_up(api_client):  # noqa: F811
    r = await api_client.get(BUNDLE, headers={"X-API-Key": "anything-at-all-000000000"})
    assert r.status_code == 401 and "no access keys" in r.json()["detail"]


@pytest.mark.asyncio
async def test_other_websites_cannot_read_the_api(api_client):  # noqa: F811
    r = await api_client.get(BUNDLE, headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers
    r = await api_client.get(BUNDLE, headers={"Origin": "http://localhost:3000"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_weak_or_shared_keys_stop_the_server_from_starting():
    with pytest.raises(ValidationError, match="at least 24"):
        Settings(_env_file=None, partner_kcg_api_key="short")
    with pytest.raises(ValidationError, match="own access key"):
        Settings(_env_file=None, partner_kcg_api_key="k" * 30, partner_svce_api_key="k" * 30)
