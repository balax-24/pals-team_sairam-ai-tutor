"""Cross-Course Typed Knowledge Hypergraph (CS301_WAD <-> CS302_RNM Warm Prior Transfer)."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import Concept, ConceptMasteryState, Student, StudentEnrollment

HYPEREDGES = [
    {
        "hyperedge_id": "hx_html_js_to_jsx",
        "kind": "COMPOSES_INTO",
        "source_course": "CS301_WAD",
        "source_concepts": ["html_structure", "js_syntax_types"],
        "target_course": "CS302_RNM",
        "target_concept": "react_jsx_components",
        "transfer_weight": 0.72,
        "rationale": "DOM element semantics + JS expressions transfer directly into JSX component synthesis.",
    },
    {
        "hyperedge_id": "hx_dom_forms_to_state",
        "kind": "ANALOGOUS_TO",
        "source_course": "CS301_WAD",
        "source_concepts": ["html_forms_inputs", "js_dom_events", "js_form_validation"],
        "target_course": "CS302_RNM",
        "target_concept": "react_props_state",
        "transfer_weight": 0.68,
        "rationale": "Imperative DOM state and event listeners map to controlled React props/state updates.",
    },
    {
        "hyperedge_id": "hx_async_fetch_to_api_hooks",
        "kind": "PREREQ",
        "source_course": "CS301_WAD",
        "source_concepts": ["js_async_fetch", "js_dom_events"],
        "target_course": "CS302_RNM",
        "target_concept": "react_api_state",
        "transfer_weight": 0.78,
        "rationale": "Promise/fetch error-handling mastery accelerates React & React Native async data hooks.",
    },
    {
        "hyperedge_id": "hx_css_flex_to_rn_flex",
        "kind": "ANALOGOUS_TO",
        "source_course": "CS301_WAD",
        "source_concepts": ["css_flexbox_grid", "css_responsive_media"],
        "target_course": "CS302_RNM",
        "target_concept": "rn_flexbox_styling",
        "transfer_weight": 0.80,
        "rationale": "CSS Flexbox axis rules transfer almost 1:1 to React Native StyleSheet flexDirection layouts.",
    },
    {
        "hyperedge_id": "hx_mysql_storage_to_async_storage",
        "kind": "ANALOGOUS_TO",
        "source_course": "CS301_WAD",
        "source_concepts": ["mysql_schema_crud", "php_sessions_auth"],
        "target_course": "CS302_RNM",
        "target_concept": "rn_async_storage_api",
        "transfer_weight": 0.60,
        "rationale": "Persistent persistence & auth token lifecycles generalize cleanly to mobile AsyncStorage.",
    },
]


async def compute_hypergraph_transfer(
    db: AsyncSession, student_id: str, apply_transfer: bool = False
) -> dict:
    student = await db.get(Student, student_id)
    if not student:
        return {"error": f"Student {student_id} not found"}

    src_rows = {
        r.concept_id: r
        for r in (
            await db.execute(
                select(ConceptMasteryState).where(
                    ConceptMasteryState.student_id == student_id,
                    ConceptMasteryState.course_id == "CS301_WAD",
                )
            )
        ).scalars().all()
    }
    tgt_rows = {
        r.concept_id: r
        for r in (
            await db.execute(
                select(ConceptMasteryState).where(
                    ConceptMasteryState.student_id == student_id,
                    ConceptMasteryState.course_id == "CS302_RNM",
                )
            )
        ).scalars().all()
    }
    tgt_concepts = {
        c.concept_id: c
        for c in (await db.execute(select(Concept).where(Concept.course_id == "CS302_RNM"))).scalars().all()
    }

    if apply_transfer and not (
        await db.execute(
            select(StudentEnrollment).where(
                StudentEnrollment.student_id == student_id,
                StudentEnrollment.course_id == "CS302_RNM",
            )
        )
    ).scalar_one_or_none():
        db.add(StudentEnrollment(student_id=student_id, course_id="CS302_RNM"))

    transfers = []
    for edge in HYPEREDGES:
        src_vals = [src_rows[cid].mastery_prob if cid in src_rows else 0.25 for cid in edge["source_concepts"]]
        geo_mean = 1.0
        for v in src_vals:
            geo_mean *= max(0.05, v)
        geo_mean = geo_mean ** (1.0 / len(src_vals))

        cid_t = edge["target_concept"]
        base_p = tgt_rows[cid_t].mastery_prob if cid_t in tgt_rows else (tgt_concepts[cid_t].p_init if cid_t in tgt_concepts else 0.25)
        boost = max(0.0, (geo_mean - 0.30) * edge["transfer_weight"] * 0.55)
        warm_prior = round(min(0.82, max(base_p, base_p + boost)), 4)

        if apply_transfer:
            row = tgt_rows.get(cid_t)
            if not row and cid_t in tgt_concepts:
                row = ConceptMasteryState(
                    student_id=student_id,
                    course_id="CS302_RNM",
                    concept_id=cid_t,
                    mastery_prob=warm_prior,
                    confidence=0.40,
                    tier="Developing" if warm_prior >= 0.45 else "Needs Remediation",
                    tracer_plugin_id="hypergraph-transfer-v1",
                )
                db.add(row)
            elif row and warm_prior > row.mastery_prob:
                row.mastery_prob = warm_prior
                row.confidence = max(row.confidence, 0.42)
                row.tier = "Proficient" if warm_prior >= 0.70 else ("Developing" if warm_prior >= 0.45 else row.tier)
                row.tracer_plugin_id = "hypergraph-transfer-v1"

        transfers.append(
            {
                "hyperedge_id": edge["hyperedge_id"],
                "kind": edge["kind"],
                "source_concepts": edge["source_concepts"],
                "source_geometric_mastery": round(geo_mean, 4),
                "target_concept": cid_t,
                "previous_prior": round(base_p, 4),
                "transferred_warm_prior": warm_prior,
                "boost": round(warm_prior - base_p, 4),
                "rationale": edge["rationale"],
            }
        )

    if apply_transfer:
        await db.commit()

    return {
        "student_id": student_id,
        "applied": apply_transfer,
        "source_course": "CS301_WAD",
        "target_course": "CS302_RNM",
        "transfers": transfers,
    }
