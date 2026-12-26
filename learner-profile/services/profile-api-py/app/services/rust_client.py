import math
import time
from collections import deque
from typing import Any
from app.services.engine_link import post_engine
from app.services.telemetry import telemetry


MODALITY_WEIGHTS = {
    "onboarding_diagnostic": 1.25,
    "quiz": 1.0,
    "lab": 1.1,
    "assignment": 1.3,
    "project": 1.6,
    "diagnostic": 1.2,
    "tutor_check": 0.8,
}
# A result that lowers mastery counts less than one that raises it: one failed try is weak evidence, repeated
# failures still add up. Keep in step with FAILURE_WEIGHT in knowledge-engine-rs/src/pabkt.rs.
FAILURE_WEIGHT = 0.30
PRIOR_EXPOSURE_BASE = {
    "Never": 0.15,
    "Basic exposure": 0.30,
    "Completed a course": 0.50,
    "Practical experience": 0.65,
}
TARGET_PROFICIENCY_TAU = {
    "Basic understanding": 0.65,
    "Application": 0.75,
    "Advanced problem-solving": 0.85,
    "Mastery": 0.90,
}
DAILY_TIME_MINUTES = {
    "15 min": 15,
    "30 min": 30,
    "1 hour": 60,
    "More than 1 hour per day": 90,
}


def compute_onboarding_prior(prior_exposure: str, self_rating: int, is_challenging: bool) -> float:
    base = PRIOR_EXPOSURE_BASE.get(prior_exposure, 0.25)
    rating_adj = (max(1, min(5, self_rating)) - 3) * 0.05
    challenge_adj = -0.10 if is_challenging else 0.0
    return max(0.08, min(0.75, base + rating_adj + challenge_adj))


def _local_validate_dag(dag: dict[str, Any]) -> dict[str, Any]:
    """In-process Kahn + DFS cycle detector mirroring Rust petgraph when Rust HTTP isn't running."""
    t0 = time.perf_counter()
    nodes = [c["concept_id"] for c in dag.get("concepts", [])]
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    indeg: dict[str, int] = {n: 0 for n in nodes}
    connected: set[str] = set()
    self_loops: list[str] = []

    for e in dag.get("edges", []):
        u, v = e["from_concept_id"], e["to_concept_id"]
        if u == v:
            self_loops.append(u)
        if u in adj and v in adj:
            adj[u].append(v)
            indeg[v] += 1
            connected.add(u)
            connected.add(v)

    orphans = [n for n in nodes if len(nodes) > 1 and n not in connected]
    if self_loops:
        return {
            "is_valid": False,
            "topological_order": [],
            "cycle_nodes": self_loops,
            "orphan_nodes": orphans,
            "duration_us": int((time.perf_counter() - t0) * 1e6),
        }

    q = deque([n for n in nodes if indeg[n] == 0])
    topo: list[str] = []
    while q:
        u = q.popleft()
        topo.append(u)
        for v in adj[u]:
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)

    if len(topo) != len(nodes):
        # Extract concrete cycle path via DFS
        color: dict[str, int] = {}
        stack: list[str] = []
        cycle_nodes: list[str] = []

        def dfs(u: str) -> bool:
            color[u] = 1
            stack.append(u)
            for v in adj[u]:
                c = color.get(v, 0)
                if c == 0 and dfs(v):
                    return True
                if c == 1:
                    pos = stack.index(v)
                    cycle_nodes.extend(stack[pos:] + [v])
                    return True
            stack.pop()
            color[u] = 2
            return False

        for n in nodes:
            if color.get(n, 0) == 0 and dfs(n):
                break
        return {
            "is_valid": False,
            "topological_order": [],
            "cycle_nodes": cycle_nodes,
            "orphan_nodes": orphans,
            "duration_us": int((time.perf_counter() - t0) * 1e6),
        }

    return {
        "is_valid": True,
        "topological_order": topo,
        "cycle_nodes": [],
        "orphan_nodes": orphans,
        "duration_us": int((time.perf_counter() - t0) * 1e6),
    }


def _classify_tier(m: float, conf: float, ev_count: int, readiness: float, has_misc: bool) -> str:
    if readiness < 0.60 and ev_count == 0:
        return "Prereq-Locked"
    if m < 0.45 or has_misc:
        return "Needs Remediation"
    if m < 0.70:
        return "Developing"
    if m < 0.85:
        return "Proficient"
    return "Mastered" if conf >= 0.70 else "Proficient"


def _compute_readiness(cid: str, cmap: dict, edges: list, mmap: dict) -> tuple[float, bool, str | None]:
    readiness = 1.0
    has_parent = False
    weakest_ratio = 2.0
    weakest_id = None
    for e in edges:
        if e["to_concept_id"] == cid and e["kind"] in ("HARD_PREREQ", "SOFT_PREREQ"):
            has_parent = True
            pm = mmap.get(e["from_concept_id"], 0.25)
            ptau = cmap.get(e["from_concept_id"], {}).get("target_mastery", 0.80)
            ratio = min(1.0, pm / max(ptau, 0.01))
            readiness *= ratio ** e["weight"]
            if ratio < weakest_ratio:
                weakest_ratio = ratio
                weakest_id = e["from_concept_id"]
    if not has_parent:
        return 1.0, False, None
    blocked = readiness < 0.60
    return max(0.0, min(1.0, readiness)), blocked, (weakest_id if blocked else None)


def _local_mastery_update(payload: dict[str, Any]) -> dict[str, Any]:
    """Exact mirror of Rust knowledge-engine-rs PA-BKT math used as in-process fallback."""
    t0 = time.perf_counter()
    dag = payload["dag"]
    cmap = {c["concept_id"]: c for c in dag["concepts"]}
    smap = {s["concept_id"]: dict(s) for s in payload["current_states"]}
    occ = payload["occurred_epoch_sec"]
    for c in dag["concepts"]:
        smap.setdefault(
            c["concept_id"],
            {
                "concept_id": c["concept_id"],
                "mastery_prob": c["p_init"],
                "confidence": 0.25,
                "last_event_epoch_sec": occ,
                "evidence_count": 0,
                "has_active_misconception": False,
            },
        )
    prev_m = {k: v["mastery_prob"] for k, v in smap.items()}
    attrs = {a["concept_id"]: a["weight"] for a in payload["attributions"]}
    topo_res = _local_validate_dag(dag)
    order = topo_res["topological_order"] if topo_res["is_valid"] else list(cmap.keys())
    score_o = max(0.0, min(1.0, float(payload["normalized_score"])))
    base_wm = MODALITY_WEIGHTS.get(payload["modality"], 1.0)
    cur_m = dict(prev_m)

    for cid in order:
        if cid in attrs and cid in cmap:
            c = cmap[cid]
            st = smap[cid]
            readiness, _, _ = _compute_readiness(cid, cmap, dag["edges"], cur_m)
            delta_days = max(0.0, (occ - st["last_event_epoch_sec"]) / 86400.0) if st["last_event_epoch_sec"] > 0 else 0.0
            m_tilde = st["mastery_prob"]
            if delta_days > 0.0:
                m_floor = 0.25 * m_tilde
                m_tilde = max(0.01, min(0.99, m_floor + (m_tilde - m_floor) * math.exp(-c["decay_lambda"] * delta_days)))
            l_m = score_o * (1.0 - c["p_slip"]) + (1.0 - score_o) * c["p_slip"]
            l_u = score_o * c["p_guess"] + (1.0 - score_o) * (1.0 - c["p_guess"])
            p_post = (m_tilde * l_m) / max(m_tilde * l_m + (1.0 - m_tilde) * l_u, 1e-12)
            w_m = base_wm * max(0.05, min(1.0, attrs[cid]))
            eta = max(0.15, min(1.50, w_m * (0.40 + 0.60 * readiness)))
            p_t_eff = max(0.01, min(0.85, c["p_learn"] * eta))
            blend = min(1.0, FAILURE_WEIGHT * max(0.25, w_m)) if p_post < m_tilde else max(0.25, min(1.0, w_m))
            m_blended = m_tilde + blend * (p_post - m_tilde)
            m_next = max(0.01, min(0.99, m_blended + (1.0 - m_blended) * p_t_eff * score_o))
            cnt = st["evidence_count"] + 1
            conf = max(0.25, min(0.99, 1.0 - math.exp(-0.45 * cnt)))
            st.update(
                mastery_prob=m_next,
                confidence=conf,
                last_event_epoch_sec=occ,
                evidence_count=cnt,
            )
            cur_m[cid] = m_next

    updated = []
    for cid in order:
        st = smap[cid]
        readiness, blocked, blocker = _compute_readiness(cid, cmap, dag["edges"], cur_m)
        tier = _classify_tier(st["mastery_prob"], st["confidence"], st["evidence_count"], readiness, st.get("has_active_misconception", False))
        updated.append(
            {
                "concept_id": cid,
                "mastery_prob": st["mastery_prob"],
                "confidence": st["confidence"],
                "tier": tier,
                "prereq_readiness": readiness,
                "prereq_blocked": blocked,
                "blocking_prereq_id": blocker,
                "delta_mastery": st["mastery_prob"] - prev_m.get(cid, st["mastery_prob"]),
            }
        )
    overall = (sum(u["mastery_prob"] for u in updated) / len(updated) * 100.0) if updated else 0.0
    return {"updated_states": updated, "overall_progress_pct": overall, "duration_us": int((time.perf_counter() - t0) * 1e6)}


class KnowledgeEngineClient:
    """Calls Rust knowledge-engine-rs HTTP/gRPC service with <150ms circuit-breaker fallback."""

    def __init__(self) -> None:
        self.simulate_dkt_failure: bool = False
        self.circuit_state: str = "CLOSED"
        self.failures: int = 0
        self.opened_at: float = 0.0

    async def validate_dag(self, dag: dict[str, Any], trace_id: str) -> dict[str, Any]:
        result = await post_engine("/v1/dag/validate", dag, timeout=0.3)
        if result is not None:
            return result
        return _local_validate_dag(dag)

    async def compute_mastery_update(self, payload: dict[str, Any], active_plugin: str = "pa-bkt-rust-v1") -> tuple[dict[str, Any], str]:
        t0 = time.perf_counter()
        trace_id = payload.get("trace_id", "tr_local")

        # Simulated neural DKT sidecar path with <200ms circuit breaker
        if active_plugin == "dkt-cm-onnx":
            if self.circuit_state == "OPEN" and (time.monotonic() - self.opened_at) < 30.0:
                res = await self._call_rust_or_local(payload)
                telemetry.emit(
                    level="WARN",
                    service="profile-api-py",
                    trace_id=trace_id,
                    course_id=payload["dag"]["course_id"],
                    plugin_id="pa-bkt-rust-v1",
                    event_name="circuit_breaker_fallback",
                    duration_us=int((time.perf_counter() - t0) * 1e6),
                    detail="Circuit OPEN for dkt-cm-onnx; served pa-bkt-rust-v1",
                )
                return res, "pa-bkt-rust-v1"

            if self.simulate_dkt_failure:
                self.failures += 1
                if self.failures >= 1:
                    self.circuit_state = "OPEN"
                    self.opened_at = time.monotonic()
                res = await self._call_rust_or_local(payload)
                telemetry.emit(
                    level="WARN",
                    service="profile-api-py",
                    trace_id=trace_id,
                    course_id=payload["dag"]["course_id"],
                    plugin_id="pa-bkt-rust-v1",
                    event_name="circuit_breaker_fallback",
                    duration_us=int((time.perf_counter() - t0) * 1e6),
                    detail="dkt-cm-onnx timed out / errored; auto-fell back to pa-bkt-rust-v1 (<200ms)",
                )
                return res, "pa-bkt-rust-v1"

        res = await self._call_rust_or_local(payload)
        return res, "pa-bkt-rust-v1"

    async def replay_history(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = await post_engine("/v1/mastery/replay", payload, timeout=0.8)
        if result is not None:
            return result
        # Deterministic local event-by-event fold
        events = sorted(payload["events"], key=lambda e: e["occurred_epoch_sec"])
        dag = payload["dag"]
        states = list(payload.get("initial_priors", []))
        if not states:
            states = [
                {
                    "concept_id": c["concept_id"],
                    "mastery_prob": c["p_init"],
                    "confidence": 0.25,
                    "last_event_epoch_sec": 0,
                    "evidence_count": 0,
                    "has_active_misconception": False,
                }
                for c in dag["concepts"]
            ]
        last_out = None
        until_sec = payload["until_epoch_sec"]
        for ev in events:
            if ev["occurred_epoch_sec"] > until_sec:
                break
            out = _local_mastery_update(
                {
                    "trace_id": payload.get("trace_id", ""),
                    "student_id_hash": payload.get("student_id_hash", ""),
                    "dag": dag,
                    "current_states": states,
                    "modality": ev["modality"],
                    "normalized_score": ev["normalized_score"],
                    "occurred_epoch_sec": ev["occurred_epoch_sec"],
                    "attributions": ev["attributions"],
                }
            )
            prev_map = {s["concept_id"]: s for s in states}
            states = [
                {
                    "concept_id": u["concept_id"],
                    "mastery_prob": u["mastery_prob"],
                    "confidence": u["confidence"],
                    "last_event_epoch_sec": ev["occurred_epoch_sec"],
                    "evidence_count": prev_map.get(u["concept_id"], {}).get("evidence_count", 0)
                    + (1 if abs(u["delta_mastery"]) > 0 else 0),
                    "has_active_misconception": prev_map.get(u["concept_id"], {}).get("has_active_misconception", False),
                }
                for u in out["updated_states"]
            ]
            last_out = out
        if last_out:
            return last_out
        return _local_mastery_update(
            {
                "dag": dag,
                "current_states": states,
                "modality": "quiz",
                "normalized_score": 0.5,
                "occurred_epoch_sec": 0,
                "attributions": [],
            }
        )

    async def _call_rust_or_local(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = await post_engine("/v1/mastery/update", payload, timeout=0.3)
        if result is not None:
            return result
        return _local_mastery_update(payload)

    async def retention_forecast(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = await post_engine("/v1/retention-forecast", payload, timeout=0.4)
        if result is not None:
            return result

        t0 = time.perf_counter()
        dag = payload["dag"]
        smap = {s["concept_id"]: s for s in payload["current_states"]}
        now = payload["now_epoch_sec"]
        threshold = max(0.30, min(0.90, float(payload.get("review_threshold", 0.70))))
        forecasts = []
        for c in dag["concepts"]:
            st = smap.get(c["concept_id"])
            stored = st["mastery_prob"] if st else c["p_init"]
            last_ep = st["last_event_epoch_sec"] if st else 0
            days_since = max(0.0, (now - last_ep) / 86400.0) if (last_ep > 0 and now > last_ep) else 0.0
            lam = c["decay_lambda"]
            floor = 0.25 * stored

            def _dec(dt: float) -> float:
                if dt <= 0.0:
                    return max(0.01, min(0.99, stored))
                return max(0.01, min(0.99, floor + (stored - floor) * math.exp(-lam * dt)))

            now_m = _dec(days_since)
            m7 = _dec(days_since + 7.0)
            m14 = _dec(days_since + 14.0)
            if now_m <= threshold:
                days_until = 0.0
            elif floor >= threshold or (stored - floor) <= 1e-9 or lam <= 0.0:
                days_until = None
            else:
                tot = -math.log((threshold - floor) / (stored - floor)) / lam
                days_until = max(0.0, round(tot - days_since, 1))
            if days_until is not None and days_until <= 3.0:
                urgency = "CRITICAL"
            elif days_until is not None and days_until <= 10.0:
                urgency = "DUE_SOON"
            elif now_m < threshold:
                urgency = "CRITICAL"
            else:
                urgency = "STABLE"
            forecasts.append(
                {
                    "concept_id": c["concept_id"],
                    "stored_mastery": stored,
                    "decayed_mastery_now": now_m,
                    "projected_7d_mastery": m7,
                    "projected_14d_mastery": m14,
                    "days_since_evidence": round(days_since, 2),
                    "days_until_review_needed": days_until,
                    "review_urgency": urgency,
                }
            )
        urgent = [
            f["concept_id"]
            for f in sorted(
                (x for x in forecasts if x["review_urgency"] != "STABLE"),
                key=lambda x: x["days_until_review_needed"] or 0.0,
            )
        ]
        return {"forecasts": forecasts, "urgent_review_queue": urgent, "duration_us": int((time.perf_counter() - t0) * 1e6)}

    async def simulate_path(self, payload: dict[str, Any]) -> dict[str, Any]:
        result = await post_engine("/v1/simulate-path", payload, timeout=0.5)
        if result is not None:
            return result

        t0 = time.perf_counter()
        dag = payload["dag"]
        cmap = {c["concept_id"]: c for c in dag["concepts"]}
        smap = {s["concept_id"]: s for s in payload["current_states"]}
        mmap = {c["concept_id"]: (smap[c["concept_id"]]["mastery_prob"] if c["concept_id"] in smap else c["p_init"]) for c in dag["concepts"]}
        children: dict[str, list[str]] = {}
        for e in dag["edges"]:
            children.setdefault(e["from_concept_id"], []).append(e["to_concept_id"])

        downstream: dict[str, int] = {}
        for c in dag["concepts"]:
            seen: set[str] = set()
            q = deque([c["concept_id"]])
            while q:
                u = q.popleft()
                for v in children.get(u, []):
                    if v not in seen:
                        seen.add(v)
                        q.append(v)
            downstream[c["concept_id"]] = len(seen)

        daily_min = max(15, int(payload.get("daily_time_minutes", 30)))
        steps = []
        for c in dag["concepts"]:
            cid = c["concept_id"]
            m = mmap[cid]
            if m >= c["target_mastery"]:
                continue
            readiness, _, _ = _compute_readiness(cid, cmap, dag["edges"], mmap)
            unlocks = downstream[cid]
            gap = max(0.05, c["target_mastery"] - m)
            priority = gap * (1.0 + 0.35 * unlocks) * (0.4 + 0.6 * readiness)
            est_min = round(max(15.0, min(180.0, (gap / 0.15) * (daily_min * 0.8))))
            steps.append(
                {
                    "rank": 0,
                    "concept_id": cid,
                    "current_mastery": round(m, 3),
                    "target_mastery": c["target_mastery"],
                    "prereq_readiness": round(readiness, 3),
                    "downstream_unlocks": unlocks,
                    "estimated_minutes": est_min,
                    "priority_score": round(priority, 3),
                }
            )
        steps.sort(key=lambda x: x["priority_score"], reverse=True)
        for idx, s in enumerate(steps):
            s["rank"] = idx + 1

        what_if_cid = payload.get("what_if_concept_id")
        what_if = None
        if what_if_cid:
            base_states = [
                smap.get(
                    c["concept_id"],
                    {
                        "concept_id": c["concept_id"],
                        "mastery_prob": c["p_init"],
                        "confidence": 0.25,
                        "last_event_epoch_sec": payload["now_epoch_sec"],
                        "evidence_count": 0,
                        "has_active_misconception": False,
                    },
                )
                for c in dag["concepts"]
            ]
            before = _local_mastery_update(
                {
                    "dag": dag,
                    "current_states": base_states,
                    "modality": "quiz",
                    "normalized_score": 0.5,
                    "occurred_epoch_sec": payload["now_epoch_sec"],
                    "attributions": [],
                }
            )
            before_blocked = {u["concept_id"] for u in before["updated_states"] if u["prereq_blocked"]}
            score = float(payload.get("what_if_score", 0.90))
            after = _local_mastery_update(
                {
                    "dag": dag,
                    "current_states": base_states,
                    "modality": "project",
                    "normalized_score": max(0.0, min(1.0, score)),
                    "occurred_epoch_sec": payload["now_epoch_sec"],
                    "attributions": [{"concept_id": what_if_cid, "weight": 1.0}],
                }
            )
            newly_unblocked = [
                u["concept_id"] for u in after["updated_states"] if not u["prereq_blocked"] and u["concept_id"] in before_blocked
            ]
            what_if = {
                "concept_id": what_if_cid,
                "simulated_score": score,
                "before_progress_pct": round(before["overall_progress_pct"], 2),
                "after_progress_pct": round(after["overall_progress_pct"], 2),
                "progress_gain_pct": round(after["overall_progress_pct"] - before["overall_progress_pct"], 2),
                "newly_unblocked_concepts": newly_unblocked,
            }
        return {"study_queue": steps[:6], "what_if": what_if, "duration_us": int((time.perf_counter() - t0) * 1e6)}


rust_client = KnowledgeEngineClient()
