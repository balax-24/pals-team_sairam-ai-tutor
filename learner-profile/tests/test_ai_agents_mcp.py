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
