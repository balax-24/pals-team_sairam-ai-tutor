"""Token-Budgeted Graph-RAG Context Engine fusing Vector Similarity + 2-Hop DAG Expansion."""
import math
import re
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import ConceptMasteryState, MisconceptionRecord
from app.services.seed_loader import build_dag_dict


def _hashed_embed(text: str, dim: int = 48) -> list[float]:
    vec = [0.0] * dim
    for tok in re.findall(r"[a-z0-9_]+", text.lower()):
        idx = hash(tok) % dim
        vec[idx] += 1.0
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


async def build_graph_rag_context(
    db: AsyncSession, student_id: str, course_id: str, query_text: str, max_tokens: int = 900
) -> dict:
    dag = await build_dag_dict(db, course_id)
    if not dag:
        return {"error": f"Course {course_id} not found"}

    m_rows = {
        r.concept_id: r
        for r in (
            await db.execute(
                select(ConceptMasteryState).where(
                    ConceptMasteryState.student_id == student_id,
                    ConceptMasteryState.course_id == course_id,
                )
            )
        ).scalars().all()
    }
    miscs = (
        await db.execute(
            select(MisconceptionRecord).where(
                MisconceptionRecord.student_id == student_id,
                MisconceptionRecord.course_id == course_id,
                MisconceptionRecord.status == "ACTIVE",
            )
        )
    ).scalars().all()
    misc_by_c: dict[str, list[str]] = {}
    for mc in miscs:
        misc_by_c.setdefault(mc.concept_id, []).append(f"{mc.misconception_code}: {mc.summary}")

    q_vec = _hashed_embed(query_text)
    adj_neighbors: dict[str, set[str]] = {}
    for e in dag["prerequisites"]:
        adj_neighbors.setdefault(e["from"], set()).add(e["to"])
        adj_neighbors.setdefault(e["to"], set()).add(e["from"])

    # Score semantic relevance first, then run 2-hop prerequisite graph expansion boost
    sim_scores = {}
    for c in dag["concepts"]:
        lo_text = " ".join(lo.get("text", "") for lo in c.get("learning_objectives", []))
        c_vec = _hashed_embed(f"{c['concept_id']} {c['name']} {c.get('description', '')} {lo_text}")
        sim_scores[c["concept_id"]] = _cos(q_vec, c_vec)

    top_seeds = sorted(sim_scores, key=lambda k: sim_scores[k], reverse=True)[:2]
    hop2_set = set(top_seeds)
    for s in list(top_seeds):
        for n1 in adj_neighbors.get(s, set()):
            hop2_set.add(n1)
            for n2 in adj_neighbors.get(n1, set()):
                hop2_set.add(n2)

    ranked = []
    for c in dag["concepts"]:
        cid = c["concept_id"]
        st = m_rows.get(cid)
        m = st.mastery_prob if st else c["p_init"]
        urgency = max(0.2, 1.0 - m) + (0.35 if cid in misc_by_c else 0.0)
        graph_prox = 1.4 if cid in top_seeds else (1.15 if cid in hop2_set else 0.65)
        score = round((0.4 + sim_scores[cid]) * urgency * graph_prox, 4)
        snippet = (
            f"[{cid}] {c['name']} | mastery={round(m*100)}% ({st.tier if st else 'Init'})"
            + (f" | blockers={list(adj_neighbors.get(cid, set()))[:2]}" if adj_neighbors.get(cid) else "")
            + (f" | active_misc={misc_by_c[cid][0]}" if cid in misc_by_c else "")
        )
        est_tokens = max(12, len(snippet.split()) + 8)
        ranked.append(
            {
                "concept_id": cid,
                "name": c["name"],
                "semantic_sim": round(sim_scores[cid], 4),
                "graph_hop_distance": 0 if cid in top_seeds else (1 if cid in hop2_set else 2),
                "relevance_score": score,
                "est_tokens": est_tokens,
                "context_snippet": snippet,
            }
        )

    ranked.sort(key=lambda x: x["relevance_score"], reverse=True)
    packed = []
    used_tokens = 0
    for item in ranked:
        if used_tokens + item["est_tokens"] > max_tokens and packed:
            continue
        packed.append(item)
        used_tokens += item["est_tokens"]

    return {
        "student_id": student_id,
        "course_id": course_id,
        "query_text": query_text,
        "token_budget": max_tokens,
        "tokens_used": used_tokens,
        "seed_concepts": top_seeds,
        "nodes_returned": len(packed),
        "context_nodes": packed,
    }
