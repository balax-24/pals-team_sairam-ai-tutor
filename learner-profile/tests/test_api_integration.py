import os
from datetime import datetime, timezone
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture
async def api_client(tmp_path, monkeypatch):
    db_file = tmp_path / "test_team1.db"
    otel_file = tmp_path / "otel.jsonl"
    art_dir = tmp_path / "minio"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")

    from app.config import settings
    settings.database_url = f"sqlite+aiosqlite:///{db_file}"
    settings.otel_logs_file = str(otel_file)
    settings.artifacts_dir = str(art_dir)
    for name in ("instructor_api_key", "partner_kcg_api_key", "partner_svce_api_key", "tutor_api_key"):
        monkeypatch.setattr(settings, name, "")  # a developer's .env may set these

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    import app.db as db_mod
    from app.services.cache import cache
    from app.services.seed_loader import seed_all_if_empty

    test_engine = create_async_engine(settings.database_url, echo=False, future=True)
    db_mod.engine = test_engine
    db_mod.AsyncSessionLocal = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)

    async with test_engine.begin() as conn:
        await conn.run_sync(db_mod.Base.metadata.create_all)
    async with db_mod.AsyncSessionLocal() as session:
        await seed_all_if_empty(session)

    await cache.clear()
    from app.main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        yield client
    await test_engine.dispose()


@pytest.mark.asyncio
async def test_seeded_courses_and_25_students(api_client: AsyncClient):
    r_c = await api_client.get("/api/v1/courses")
    assert r_c.status_code == 200
    cids = {c["course_id"] for c in r_c.json()["courses"]}
    assert {"CS301_WAD", "CS302_RNM"}.issubset(cids)

    r_s = await api_client.get("/api/v1/students")
    assert r_s.status_code == 200
    assert r_s.json()["total"] == 25

    r_arjun = await api_client.get("/api/v1/students/STU-2026-042/context-bundle?course_id=CS301_WAD&view=tutor")
    assert r_arjun.status_code == 200
    bundle = r_arjun.json()
    assert bundle["student"]["onboarding"]["diagnostic_completed"] is True
    assert len(bundle["active_misconceptions"]) >= 1
    assert bundle["active_misconceptions"][0]["code"] == "MISSING_PREVENT_DEFAULT"


@pytest.mark.asyncio
async def test_12_question_onboarding_and_short_diagnostic_flow(api_client: AsyncClient):
    r_new = await api_client.post("/api/v1/students", json={
        "student_id": "STU-2026-999",
        "full_name": "Test Learner",
        "program": "B.E. CSE",
        "year_of_study": 3,
        "semester": 5,
        "course_ids": ["CS301_WAD", "CS302_RNM"],
    })
    assert r_new.status_code == 201

    r_ob = await api_client.post("/api/v1/students/STU-2026-999/onboarding", json={
        "course_id": "CS301_WAD",
        "prior_exposure": "Basic exposure",
        "self_rated_understanding": 4,
        "challenging_concept_ids": ["js_form_validation"],
        "primary_objective": "Develop practical skills",
        "target_proficiency": "Mastery",
        "explanation_preference": "Step-by-step",
        "preferred_materials": ["Interactive exercises", "Diagrams"],
        "tutor_assistance_preference": "Give hints",
        "daily_time_commitment": "1 hour",
    })
    assert r_ob.status_code == 201
    ob_data = r_ob.json()
    assert ob_data["baseline_source"] == "SELF_REPORTED"
    assert ob_data["derived_target_mastery"] == 0.90
    assert len(ob_data["diagnostic_questions"]) == 6

    r_diag = await api_client.post("/api/v1/students/STU-2026-999/diagnostic-baseline", json={
        "course_id": "CS301_WAD",
        "answers": [
            {"question_id": "diag_wad_1", "concept_id": "html_forms_inputs", "selected_index": 1},
            {"question_id": "diag_wad_4", "concept_id": "js_form_validation", "selected_index": 0},
        ],
    })
    assert r_diag.status_code == 200
    assert r_diag.json()["baseline_source"] == "DIAGNOSTIC_VERIFIED"
    assert r_diag.json()["score_pct"] == 50.0


@pytest.mark.asyncio
async def test_dag_cycle_rejection_and_temporal_replay(api_client: AsyncClient):
    dag = (await api_client.get("/api/v1/courses/CS301_WAD/dag")).json()
    assert dag["is_valid"] is True

    # Introduce a cycle: mysql_prepared_queries -> html_structure
    cyclic = {
        "course_id": dag["course_id"],
        "title": dag["title"],
        "version": "1.0.1",
        "topics": dag["topics"],
        "concepts": dag["concepts"],
        "prerequisites": dag["prerequisites"] + [
            {"from": "mysql_prepared_queries", "to": "html_structure", "weight": 0.9, "kind": "HARD_PREREQ"}
        ],
    }
    r_bad = await api_client.put("/api/v1/courses/CS301_WAD/dag", json=cyclic)
    assert r_bad.status_code == 422
    assert len(r_bad.json()["cycle_nodes"]) >= 2

    # Idempotency & Replay parity check
    evt_payload = {
        "idempotency_key": "pytest_svce_chk_001",
        "student_id": "STU-2026-042",
        "course_id": "CS301_WAD",
        "source_team": "TEAM_3_KCG",
        "event_type": "TUTOR_CHECK_COMPLETED",
        "modality": "tutor_check",
        "occurred_at": datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc).isoformat(),
        "normalized_score": 0.90,
        "concept_attributions": [{"concept_id": "js_form_validation", "weight": 1.0}],
        "evidence": {"summary": "Tutor follow-up passed"},
    }
    r1 = await api_client.post("/api/v1/events", json=evt_payload)
    assert r1.status_code == 201
    assert r1.json()["idempotency_replay"] is False

    r2 = await api_client.post("/api/v1/events", json=evt_payload)
    assert r2.status_code == 200
    assert r2.json()["idempotency_replay"] is True

    r_rep = await api_client.post("/api/v1/students/STU-2026-042/replay?course_id=CS301_WAD")
    assert r_rep.status_code == 200
    assert r_rep.json()["events_replayed"] >= 9


@pytest.mark.asyncio
async def test_ai_hitl_approval_and_circuit_breaker_fallback(api_client: AsyncClient):
    # Pending HITL proposal exists from seed; approve it and verify concept joins DAG
    r_list = await api_client.get("/api/v1/agents/approvals?status=PENDING_APPROVAL")
    assert r_list.status_code == 200
    approvals = r_list.json()["approvals"]
    assert len(approvals) >= 1
    aid = approvals[0]["approval_id"]

    r_app = await api_client.post(f"/api/v1/agents/approvals/{aid}/approve", json={"reviewer_id": "balaharish", "reviewer_notes": "Verified"})
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "APPROVED"

    dag_after = (await api_client.get("/api/v1/courses/CS301_WAD/dag")).json()
    assert any(c["concept_id"] == "php_pdo_transactions" for c in dag_after["concepts"])

    # Simulate dkt-cm-onnx failure -> verify <200ms fallback to pa-bkt-rust-v1 & OTel log
    r_plug = await api_client.patch("/api/v1/plugins/KnowledgeTracerPlugin", json={
        "active_plugin_id": "dkt-cm-onnx",
        "simulate_failure": True,
    })
    assert r_plug.status_code == 200

    r_evt = await api_client.post("/api/v1/events", json={
        "idempotency_key": "pytest_chaos_fallback_001",
        "student_id": "STU-2026-042",
        "course_id": "CS301_WAD",
        "source_team": "TEAM_2_SVCE",
        "event_type": "QUIZ_SUBMITTED",
        "modality": "quiz",
        "occurred_at": datetime(2026, 12, 16, 13, 0, tzinfo=timezone.utc).isoformat(),
        "normalized_score": 0.85,
        "concept_attributions": [{"concept_id": "js_form_validation", "weight": 1.0}],
    })
    assert r_evt.status_code == 201
    assert r_evt.json()["tracer_plugin_used"] == "pa-bkt-rust-v1"

    r_logs = await api_client.get("/api/v1/telemetry/logs")
    assert r_logs.status_code == 200
    assert any(l["event_name"] == "circuit_breaker_fallback" for l in r_logs.json()["logs"])


@pytest.mark.asyncio
async def test_retention_forecast_simulator_cohort_analytics_and_syllabus(api_client: AsyncClient):
    r_fc = await api_client.get("/api/v1/students/STU-2026-042/retention-forecast?course_id=CS301_WAD")
    assert r_fc.status_code == 200
    fc = r_fc.json()
    assert len(fc["forecasts"]) >= 15

    r_sim = await api_client.post(
        "/api/v1/students/STU-2026-042/simulate-path?course_id=CS301_WAD",
        json={"what_if_concept_id": "js_form_validation", "what_if_score": 0.95},
    )
    assert r_sim.status_code == 200
    sim = r_sim.json()
    assert len(sim["study_queue"]) >= 1
    assert sim["what_if"]["after_progress_pct"] >= sim["what_if"]["before_progress_pct"]

    r_ana = await api_client.get("/api/v1/courses/CS301_WAD/analytics")
    assert r_ana.status_code == 200
    ana = r_ana.json()
    assert len(ana["top_bottlenecks"]) == 5

    # Multi-concept syllabus ingestion -> HITL -> approve
    r_ing = await api_client.post(
        "/api/v1/courses/CS301_WAD/ingest-syllabus",
        files={"file": ("advanced_security.md", b"# Web Security\n1. CSRF Token Protection\n2. Content Security Policy Headers\n", "text/markdown")},
    )
    assert r_ing.status_code == 202
    assert r_ing.json()["extracted_concepts"] >= 2
    aid = r_ing.json()["approval_id"]
    r_app = await api_client.post(f"/api/v1/agents/approvals/{aid}/approve", json={"reviewer_id": "balaharish", "reviewer_notes": "Multi-concept ok"})
    assert r_app.status_code == 200


@pytest.mark.asyncio
async def test_moonshot_horizon_1_through_4_endpoints(api_client: AsyncClient):
    # H1: Causal Counterfactual, BOED Probe, Hypergraph Transfer
    r_cf = await api_client.post(
        "/api/v1/students/STU-2026-042/causal-counterfactual",
        json={"course_id": "CS301_WAD", "do_concept_id": "js_form_validation", "do_mastery": 0.92},
    )
    assert r_cf.status_code == 200
    assert "average_treatment_effect_pct" in r_cf.json()

    r_boed = await api_client.post(
        "/api/v1/students/STU-2026-042/adaptive-diagnostic/next",
        json={"course_id": "CS301_WAD", "observations": [{"concept_id": "html_structure", "is_correct": True}]},
    )
    assert r_boed.status_code == 200
    assert r_boed.json()["recommended_next"]["eig_bits"] > 0

    r_hx = await api_client.post("/api/v1/hypergraph/transfer", json={"student_id": "STU-2026-042", "apply_transfer": False})
    assert r_hx.status_code == 200
    assert len(r_hx.json()["transfers"]) >= 5

    # H2: Disentangled DKT, Conformal Bounds, AST Code Binder
    r_dkt = await api_client.post(
        "/api/v1/students/STU-2026-042/dkt-disentangle",
        json={"course_id": "CS301_WAD", "target_concept_id": "js_form_validation", "observed_score": 0.88},
    )
    assert r_dkt.status_code == 200
    assert len(r_dkt.json()["latent_vector_3d"]) == 3

    r_conf = await api_client.get("/api/v1/students/STU-2026-042/conformal-bounds?course_id=CS301_WAD")
    assert r_conf.status_code == 200
    assert r_conf.json()["coverage_level"] == 0.9

    r_ast = await api_client.post(
        "/api/v1/events/code-submission",
        json={"student_id": "STU-2026-042", "course_id": "CS301_WAD", "language": "php", "code": "$pdo->prepare('SELECT 1');", "commit_as_event": True},
    )
    assert r_ast.status_code == 200
    assert r_ast.json()["event_ingested"] is True

    # H3: Twin Sim, Self-Heal Audit, Graph-RAG
    r_tw = await api_client.post("/api/v1/courses/CS301_WAD/twin-stress-test", json={"num_twins": 500, "weeks": 8})
    assert r_tw.status_code == 200
    assert r_tw.json()["num_twins"] == 500

    r_sh = await api_client.post("/api/v1/courses/CS301_WAD/self-heal/audit?stage_hitl=false")
    assert r_sh.status_code == 200

    r_rag = await api_client.post(
        "/api/v1/students/STU-2026-042/graph-rag-context",
        json={"course_id": "CS301_WAD", "query_text": "javascript fetch validation", "max_tokens": 450},
    )
    assert r_rag.status_code == 200
    assert r_rag.json()["tokens_used"] <= 450

    # H4: ZKP Skill Passport + Verify, CLT Load, CRDT Sync, DP Federated
    r_zkp = await api_client.post(
        "/api/v1/students/STU-2026-042/zkp-passport",
        json={"course_id": "CS301_WAD", "threshold": 0.60, "min_events": 0},
    )
    assert r_zkp.status_code == 200
    r_ver = await api_client.post("/api/v1/zkp/verify", json=r_zkp.json())
    assert r_ver.status_code == 200
    assert r_ver.json()["valid"] is True

    r_clt = await api_client.post("/api/v1/students/STU-2026-042/cognitive-load", json={"local_hour_ist": 21})
    assert r_clt.status_code == 200
    assert "recommended_scaffolding_mode" in r_clt.json()

    r_crdt = await api_client.post(
        "/api/v1/events/crdt-sync",
        json={
            "events": [
                {
                    "idempotency_key": "pytest_crdt_sync_01",
                    "student_id": "STU-2026-042",
                    "course_id": "CS301_WAD",
                    "source_team": "PORTAL_UI",
                    "event_type": "OFFLINE_EDGE_PRACTICE",
                    "modality": "quiz",
                    "occurred_at": datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc).isoformat(),
                    "normalized_score": 0.88,
                    "concept_attributions": [{"concept_id": "js_form_validation", "weight": 1.0}],
                }
            ]
        },
    )
    assert r_crdt.status_code == 200
    assert r_crdt.json()["synced_count"] == 1

    r_fed = await api_client.post(
        "/api/v1/federated/contribute",
        json={"campus_id": "KCG_TEST", "concept_deltas": {"js_async_fetch": 0.04}, "sample_count": 20, "epsilon": 1.2},
    )
    assert r_fed.status_code == 200
    assert r_fed.json()["global_summary"]["total_rounds"] >= 3


@pytest.mark.asyncio
async def test_assisted_results_are_kept_but_do_not_change_mastery(api_client):
    url = "/api/v1/students/STU-2026-001"

    async def mastery():
        bundle = (await api_client.get(f"{url}/context-bundle", params={"course_id": "CS301_WAD", "view": "tutor"})).json()
        return {m["concept_id"]: m["mastery"] for m in bundle["mastery_states"]}

    def event(key, assisted):
        return {
            "idempotency_key": key, "student_id": "STU-2026-001", "course_id": "CS301_WAD", "source_team": "TEAM_2_SVCE",
            "event_type": "CODE_SUBMITTED", "modality": "lab", "occurred_at": datetime.now(timezone.utc).isoformat(),
            "normalized_score": 1.0, "concept_attributions": [{"concept_id": "css_flexbox_grid", "weight": 1.0}],
            "evidence": {"assisted": assisted},
        }

    before = await mastery()
    replay_before = (await api_client.post(f"{url}/replay")).json()
    r = await api_client.post("/api/v1/events", json=event("assisted-1", True))
    assert r.status_code == 201 and r.json()["counted"] is False
    assert await mastery() == before
    stored = (await api_client.get(f"{url}/events")).json()["events"]
    assert any(e["evidence"].get("assisted") for e in stored)
    replay_after = (await api_client.post(f"{url}/replay")).json()
    assert replay_after["events_replayed"] == replay_before["events_replayed"]
    assert replay_after["overall_progress_pct"] == replay_before["overall_progress_pct"]

    r = await api_client.post("/api/v1/events", json=event("alone-1", False))
    assert r.json()["counted"] is True
    assert (await mastery())["css_flexbox_grid"] > before["css_flexbox_grid"]
