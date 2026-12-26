"""How much one result may move mastery. The Rust engine has the same numbers in engine_tests.rs."""

import pytest

from app.services.rust_client import _local_mastery_update

CONCEPT = {
    "concept_id": "html_forms_inputs", "target_mastery": 0.85, "decay_lambda": 0.015,
    "p_init": 0.30, "p_learn": 0.22, "p_slip": 0.10, "p_guess": 0.20,
}


def after(mastery, scores, modality="lab"):
    seen = []
    for i, score in enumerate(scores):
        out = _local_mastery_update({
            "dag": {"concepts": [CONCEPT], "edges": []},
            "current_states": [{
                "concept_id": "html_forms_inputs", "mastery_prob": mastery, "confidence": 0.60,
                "last_event_epoch_sec": 1000, "evidence_count": 2 + i, "has_active_misconception": False,
            }],
            "modality": modality, "normalized_score": score, "occurred_epoch_sec": 1000,
            "attributions": [{"concept_id": "html_forms_inputs", "weight": 1.0}],
        })
        mastery = out["updated_states"][0]["mastery_prob"]
        seen.append(round(mastery, 4))
    return seen


def test_one_failure_is_weak_evidence_but_failures_add_up():
    assert after(0.60, [0, 0, 0, 1]) == [0.4541, 0.3353, 0.2442, 0.6912]


@pytest.mark.parametrize("mastery", [0.3, 0.6, 0.8, 0.95])
def test_a_better_score_never_gives_lower_mastery(mastery):
    results = [after(mastery, [s / 20])[0] for s in range(21)]
    assert results == sorted(results)
    assert results[0] < mastery < results[-1]


def test_a_test_counts_more_against_mastery_than_a_practice_check():
    project, lab, check = (after(0.60, [0], m)[0] for m in ("project", "lab", "tutor_check"))
    assert project < lab < check < 0.60
