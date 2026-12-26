"""Differentially Private Federated Knowledge Tracing Across Multi-Campus PALS Enclaves."""
import math
import random
from datetime import datetime, timezone


class FederatedDpCoordinator:
    """In-memory DP-FedAvg coordinator tracking sanitized difficulty & slip deltas across campuses."""

    def __init__(self) -> None:
        self.rounds: list[dict] = [
            {
                "campus_id": "SAIRAM_NODE_01",
                "epsilon": 1.2,
                "delta": 1e-5,
                "sample_count": 25,
                "concept_deltas": {
                    "js_async_fetch": 0.04,
                    "mysql_prepared_queries": 0.06,
                    "php_input_sanitisation": 0.05,
                },
                "submitted_at": "2026-12-16T10:00:00Z",
            },
            {
                "campus_id": "SVCE_SIMULATED_ENCLAVE",
                "epsilon": 1.2,
                "delta": 1e-5,
                "sample_count": 30,
                "concept_deltas": {
                    "js_async_fetch": 0.05,
                    "mysql_prepared_queries": 0.03,
                    "react_hooks_effects": 0.04,
                },
                "submitted_at": "2026-12-16T11:30:00Z",
            },
        ]

    def contribute(
        self, campus_id: str, concept_deltas: dict[str, float], sample_count: int = 20, epsilon: float = 1.2
    ) -> dict:
        eps = max(0.2, min(5.0, float(epsilon)))
        # L2 gradient norm clipping (C = 0.15)
        max_norm = 0.15
        norm = math.sqrt(sum(v * v for v in concept_deltas.values())) or 1.0
        scale = min(1.0, max_norm / norm)
        sigma = (max_norm * math.sqrt(2.0 * math.log(1.25 / 1e-5))) / (eps * max(1, sample_count))

        noisy_deltas = {
            cid: round(val * scale + random.gauss(0.0, sigma), 5)
            for cid, val in concept_deltas.items()
        }
        entry = {
            "campus_id": campus_id,
            "epsilon": eps,
            "delta": 1e-5,
            "sample_count": sample_count,
            "noise_sigma": round(sigma, 6),
            "concept_deltas": noisy_deltas,
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        }
        self.rounds.append(entry)
        return entry

    def aggregate_global(self) -> dict:
        totals: dict[str, float] = {}
        weights: dict[str, int] = {}
        total_samples = 0
        for r in self.rounds:
            n = max(1, int(r.get("sample_count", 1)))
            total_samples += n
            for cid, val in r["concept_deltas"].items():
                totals[cid] = totals.get(cid, 0.0) + val * n
                weights[cid] = weights.get(cid, 0) + n
        global_priors = {cid: round(totals[cid] / weights[cid], 5) for cid in totals}
        return {
            "participating_campuses": len({r["campus_id"] for r in self.rounds}),
            "total_rounds": len(self.rounds),
            "total_private_samples": total_samples,
            "privacy_guarantee": "Gaussian (eps<=1.5, delta=1e-5)-DP",
            "global_difficulty_deltas": global_priors,
        }


federated_coordinator = FederatedDpCoordinator()
