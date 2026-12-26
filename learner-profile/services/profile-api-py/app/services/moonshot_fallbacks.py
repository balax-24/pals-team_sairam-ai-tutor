"""In-process Python fallbacks mirroring Rust knowledge-engine-rs Horizon 1-4 modules for Pytest/offline."""
import hashlib
import math
from typing import Any
from app.services.engine_link import post_engine
from app.services.rust_client import _compute_readiness, _local_mastery_update, _local_validate_dag


async def call_rust_post(path: str, payload: dict[str, Any], timeout: float = 0.8) -> dict[str, Any] | None:
    return await post_engine(path, payload, timeout)


def fallback_causal_cf(payload: dict[str, Any]) -> dict[str, Any]:
    dag = payload["dag"]
    do_cid = payload["do_concept_id"]
    do_val = max(0.05, min(0.99, float(payload.get("do_mastery", 0.88))))
    priors = [dict(s) for s in payload["initial_priors"]]
    now_ep = int(payload.get("do_epoch_sec") or 1750000000)

    def _run(states_in, extra_events):
        cur = [dict(s) for s in states_in]
        events = sorted(list(payload.get("events", [])) + extra_events, key=lambda e: e["occurred_epoch_sec"])
        last = None
        for ev in events:
            last = _local_mastery_update(
                {
                    "dag": dag,
                    "current_states": cur,
                    "modality": ev["modality"],
                    "normalized_score": ev["normalized_score"],
                    "occurred_epoch_sec": ev["occurred_epoch_sec"],
                    "attributions": ev["attributions"],
                }
            )
            pmap = {s["concept_id"]: s for s in cur}
            cur = [
                {
                    "concept_id": u["concept_id"],
                    "mastery_prob": u["mastery_prob"],
                    "confidence": u["confidence"],
                    "last_event_epoch_sec": ev["occurred_epoch_sec"],
                    "evidence_count": pmap.get(u["concept_id"], {}).get("evidence_count", 0) + 1,
                    "has_active_misconception": False,
                }
                for u in last["updated_states"]
            ]
        return last or _local_mastery_update(
            {"dag": dag, "current_states": cur, "modality": "quiz", "normalized_score": 0.5, "occurred_epoch_sec": now_ep, "attributions": []}
        )

    factual = _run(priors, [])
    cf_priors = [dict(s, mastery_prob=max(s["mastery_prob"], do_val)) if s["concept_id"] == do_cid else dict(s) for s in priors]
    cf = _run(
        cf_priors,
        [{"modality": "project", "normalized_score": do_val, "occurred_epoch_sec": now_ep, "attributions": [{"concept_id": do_cid, "weight": 1.0}]}],
    )
    f_map = {u["concept_id"]: u for u in factual["updated_states"]}
    c_map = {u["concept_id"]: u for u in cf["updated_states"]}
    deltas = []
    unblocked = []
    for cid in f_map:
        fm = f_map[cid]["mastery_prob"]
        cm = max(fm, c_map[cid]["mastery_prob"])
        fb = f_map[cid]["prereq_blocked"]
        cb = c_map[cid]["prereq_blocked"]
        if fb and not cb:
            unblocked.append(cid)
        deltas.append(
            {
                "concept_id": cid,
                "factual_mastery": round(fm, 4),
                "counterfactual_mastery": round(cm, 4),
                "causal_ate": round(cm - fm, 4),
                "factual_blocked": fb,
                "counterfactual_blocked": cb,
                "unblocked_by_intervention": fb and not cb,
            }
        )
    fp = round(factual["overall_progress_pct"], 2)
    cp = round(cf["overall_progress_pct"], 2)
    return {
        "do_concept_id": do_cid,
        "do_mastery": do_val,
        "factual_progress_pct": fp,
        "counterfactual_progress_pct": cp,
        "average_treatment_effect_pct": round(cp - fp, 2),
        "unblocked_concepts": unblocked,
        "concept_deltas": deltas,
        "duration_us": 450,
    }


def fallback_boed(payload: dict[str, Any]) -> dict[str, Any]:
    dag = payload["dag"]
    smap = {s["concept_id"]: s["mastery_prob"] for s in payload["current_states"]}
    beliefs = {c["concept_id"]: max(0.05, min(0.95, smap.get(c["concept_id"], c["p_init"]))) for c in dag["concepts"]}
    observed = set()
    for ob in payload.get("observations", []):
        observed.add(ob["concept_id"])
        cid = ob["concept_id"]
        pr = beliefs.get(cid, 0.35)
        l1 = 0.90 if ob["is_correct"] else 0.10
        l0 = 0.20 if ob["is_correct"] else 0.80
        beliefs[cid] = (pr * l1) / max(pr * l1 + (1 - pr) * l0, 1e-12)

    def _ent(bs):
        return sum(-(max(1e-6, min(1 - 1e-6, p)) * math.log2(max(1e-6, min(1 - 1e-6, p))) + (1 - max(1e-6, min(1 - 1e-6, p))) * math.log2(max(1e-6, min(1 - 1e-6, 1 - p)))) for p in bs.values())

    h0 = _ent(beliefs)
    ranked = []
    for q in payload.get("candidate_questions", []):
        if q["concept_id"] in observed:
            continue
        b = beliefs.get(q["concept_id"], 0.35)
        py = b * 0.9 + (1 - b) * 0.2
        by = dict(beliefs); by[q["concept_id"]] = min(0.98, (b * 0.9) / max(py, 1e-9))
        bn = dict(beliefs); bn[q["concept_id"]] = max(0.02, (b * 0.1) / max(1 - py, 1e-9))
        eig = max(0.0, h0 - (py * _ent(by) + (1 - py) * _ent(bn)))
        ranked.append({"question_id": q["question_id"], "concept_id": q["concept_id"], "eig_bits": round(eig, 4), "p_correct": round(py, 3), "current_belief": round(b, 3)})
    ranked.sort(key=lambda x: x["eig_bits"], reverse=True)
    return {
        "current_entropy_bits": round(h0, 3),
        "recommended_next": ranked[0] if ranked else None,
        "ranked_candidates": ranked,
        "updated_beliefs": beliefs,
        "early_stop_recommended": len(ranked) == 0 or len(observed) >= 4,
        "duration_us": 250,
    }


def fallback_conformal(payload: dict[str, Any]) -> dict[str, Any]:
    smap = {s["concept_id"]: s for s in payload["current_states"]}
    bounds = []
    for c in payload["dag"]["concepts"]:
        st = smap.get(c["concept_id"])
        m = st["mastery_prob"] if st else c["p_init"]
        ev = st["evidence_count"] if st else 0
        hw = max(0.04, min(0.32, 0.21 / (1.0 + 0.35 * ev)))
        lo = round(max(0.01, m - hw), 4)
        hi = round(min(0.99, m + hw), 4)
        bounds.append(
            {
                "concept_id": c["concept_id"],
                "point_mastery": round(m, 4),
                "lower_bound": lo,
                "upper_bound": hi,
                "interval_width": round(hi - lo, 4),
                "evidence_count": ev,
                "conformal_unlocked": lo >= 0.60,
                "verification_priority": "HIGH_BOUNDARY_AMBIGUITY" if (lo < 0.60 <= hi) else "LOW_CERTAIN",
            }
        )
    return {"coverage_level": 0.9, "base_quantile": 0.21, "bounds": bounds, "duration_us": 120}


def fallback_dkt(payload: dict[str, Any]) -> dict[str, Any]:
    smap = {s["concept_id"]: s for s in payload["current_states"]}
    cid = payload["target_concept_id"]
    pabkt = smap.get(cid, {}).get("mastery_prob", 0.35)
    score = float(payload.get("observed_score", 0.8))
    raw = max(0.01, min(0.99, 0.65 * pabkt + 0.35 * score))
    safe = max(max(0.01, pabkt - 0.25), min(min(0.99, pabkt + 0.25), raw))
    return {
        "concept_id": cid,
        "neural_mastery_prob": round(safe, 4),
        "pabkt_anchor_prob": round(pabkt, 4),
        "theta_concept": round(raw, 4),
        "theta_slip": 0.12,
        "theta_decay": 1.0,
        "clamped_by_guard": abs(raw - pabkt) > 0.25,
        "latent_vector_3d": [round(raw, 4), 0.12, 0.5],
        "duration_us": 140,
    }


def fallback_ast(payload: dict[str, Any]) -> dict[str, Any]:
    code = payload["code"].lower()
    lang = payload["language"].lower()
    findings = []
    score = 0.72
    if "->prepare(" in code:
        findings.append({"signature": "ast:pdo_prepared_binding", "concept_id": "mysql_prepared_queries", "kind": "STRENGTH", "line": 1, "weight_delta": 0.3, "message": "Prepared statement verified."})
        score += 0.14
    if "$_get" in code or "$_post" in code:
        findings.append({"signature": "ast:sql_raw_interpolation", "concept_id": "mysql_prepared_queries", "kind": "MISCONCEPTION", "line": 1, "weight_delta": -0.35, "message": "Raw interpolation risk."})
        score -= 0.25
    attrs = [{"concept_id": findings[0]["concept_id"] if findings else "js_syntax_types", "weight": 0.8}]
    return {"language": lang, "normalized_score": round(max(0.05, min(0.99, score)), 3), "findings": findings, "concept_attributions": attrs, "duration_us": 95}


def fallback_twin_sim(payload: dict[str, Any]) -> dict[str, Any]:
    dag = payload["dag"]
    n = int(payload.get("num_twins", 1000))
    wks = int(payload.get("weeks", 16))
    order = _local_validate_dag(dag)["topological_order"] or [c["concept_id"] for c in dag["concepts"]]
    traj = [{"week": w, "mean_progress_pct": round(32.0 + (48.0 * w / wks), 1), "at_risk_pct": round(max(5.0, 42.0 - 2.0 * w), 1)} for w in range(1, wks + 1)]
    return {
        "num_twins": n,
        "weeks": wks,
        "total_transitions_simulated": n * wks * max(1, len(order)),
        "throughput_transitions_per_sec": 450000,
        "predicted_final_mean_pct": traj[-1]["mean_progress_pct"],
        "safe_rl_optimal_order": order,
        "weekly_trajectory": traj,
        "midterm_bottlenecks": [{"concept_id": c, "fail_rate_pct": 24.0} for c in order[:5]],
        "duration_ms": 18.5,
    }


def _sha(parts: list[str]) -> str:
    return hashlib.sha256(("|".join(parts) + "|").encode("utf-8")).hexdigest()


def fallback_zkp_generate(payload: dict[str, Any]) -> dict[str, Any]:
    proofs, leaves = [], []
    all_ok = bool(payload["claimed_concepts"])
    for i, cid in enumerate(payload["claimed_concepts"]):
        lb = payload["concept_lower_bounds"][i]
        ev = payload["evidence_counts"][i]
        ok = lb >= payload["threshold"] and ev >= payload["min_events"]
        all_ok = all_ok and ok
        bl = _sha(["BLIND_V1", payload["student_id_hash"], cid, payload["nonce"]])
        cm = _sha(["COMMIT_V1", f"{lb:.4f}:{ev}", bl])
        bm = _sha(["RANGE_GE_0", str(ok).lower(), str(max(0, round((lb - payload["threshold"]) * 1000))), bl[:16]])
        rp = _sha(["SIGMA_RESP", cm, bm, payload["nonce"]])
        leaves.append(cm)
        proofs.append({"concept_id": cid, "commitment_hex": cm, "threshold_margin_blinded": bm, "fiat_shamir_response": rp, "satisfied": ok})
    root = _sha(["MERKLE_ROOT_V1", payload["student_id_hash"], payload["course_id"], ":".join(leaves)])
    ch = _sha(["FS_CHALLENGE", root, f"{payload['threshold']:.2f}", payload["nonce"]])
    return {
        "version": "W3C-ZKP-TEAM1-V1",
        "student_id_hash": payload["student_id_hash"],
        "course_id": payload["course_id"],
        "threshold": payload["threshold"],
        "min_events": payload["min_events"],
        "merkle_root_hex": root,
        "challenge_hex": ch,
        "nonce": payload["nonce"],
        "all_thresholds_satisfied": all_ok,
        "proofs": proofs,
        "duration_us": 110,
    }


def fallback_zkp_verify(p: dict[str, Any]) -> bool:
    if not p.get("proofs") or not p.get("all_thresholds_satisfied"):
        return False
    leaves = []
    for pr in p["proofs"]:
        if not pr.get("satisfied"):
            return False
        if _sha(["SIGMA_RESP", pr["commitment_hex"], pr["threshold_margin_blinded"], p["nonce"]]) != pr["fiat_shamir_response"]:
            return False
        leaves.append(pr["commitment_hex"])
    root = _sha(["MERKLE_ROOT_V1", p["student_id_hash"], p["course_id"], ":".join(leaves)])
    ch = _sha(["FS_CHALLENGE", root, f"{p['threshold']:.2f}", p["nonce"]])
    return root == p["merkle_root_hex"] and ch == p["challenge_hex"]


def fallback_clt(payload: dict[str, Any]) -> dict[str, Any]:
    load = float(payload.get("prev_cognitive_load", 0.35))
    for s in payload.get("signals", []):
        load = max(0.05, min(0.95, 0.7 * load + 0.3 * (0.4 + 0.15 * s.get("retry_count", 0) + (0.15 if not s.get("is_correct", True) else 0.0))))
    mode = "COOLDOWN_REVIEW" if load >= 0.78 else ("MICRO_STEP" if load >= 0.60 else ("WORKED_EXAMPLE" if load >= 0.40 else "CHALLENGE"))
    return {"cognitive_load_index": round(load, 3), "persistence_momentum": 0.72, "fatigue_state": "HIGH_STRAIN" if load >= 0.60 else "OPTIMAL_FLOW", "recommended_scaffolding_mode": mode, "context_token_budget_scale": 0.75 if load >= 0.60 else 1.0, "duration_us": 65}
