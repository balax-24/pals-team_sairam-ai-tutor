"""Deterministic generator for the 25-student longitudinal validation cohort."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE_TIME = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

ARCHETYPES = [
    ("Fast-Track", 5, "Practical experience", 5, "Mastery", "Real-world examples", "Give hints", "More than 1 hour per day"),
    ("Balanced", 8, "Completed a course", 3, "Advanced problem-solving", "Step-by-step", "Explain step-by-step", "1 hour"),
    ("Prerequisite-Blocked", 7, "Basic exposure", 3, "Mastery", "Step-by-step", "Give hints", "1 hour"),
    ("Retention-Decayed", 5, "Completed a course", 4, "Application", "Practical demonstrations", "Show similar examples", "30 min"),
]

NAMES = [
    "Aarav Mehta", "Divya Nair", "Karthik Subramanian", "Sneha Iyer", "Rohan Kulkarni",
    "Ananya Krishnan", "Vikram Rajesh", "Pooja Natarajan", "Siddharth Menon", "Meera Balasubramanian",
    "Harish Venkatesh", "Nandini Prakash", "Pranav Srinivasan", "Keerthana Devi", "Aditya Narayanan",
    "Arjun K.", "Lakshmi Narayan", "Varun Sundaram", "Shruti Ramesh", "Nikhil Raghavan",
    "Ishaan Verma", "Kavya Mohan", "Deepak Shankar", "Rhea Thomas", "Tarun Gopalakrishnan",
]

def build_cohort():
    students = []
    idx = 0
    for arch_name, count, prior_exp, self_rate, target_prof, expl_pref, assist_pref, daily_time in ARCHETYPES:
        for j in range(count):
            sid = "STU-2026-042" if (arch_name == "Prerequisite-Blocked" and j == 2) else f"STU-2026-{idx + 1:03d}"
            name = "Arjun K." if sid == "STU-2026-042" else NAMES[idx]
            course_id = "CS301_WAD" if (sid == "STU-2026-042" or idx % 4 != 3) else "CS302_RNM"

            if course_id == "CS301_WAD":
                challenging = ["js_form_validation", "php_input_sanitisation"] if arch_name in ("Prerequisite-Blocked", "Retention-Decayed") else ["mysql_prepared_queries"]
                events = _wad_events(sid, arch_name)
            else:
                challenging = ["react_hooks_effects", "rn_async_storage_api"]
                events = _rnm_events(sid, arch_name)

            students.append({
                "student_id": sid,
                "full_name": name,
                "email": f"{sid.lower()}@example.com",
                "program": "B.E. Computer Science and Engineering",
                "year_of_study": 3,
                "semester": 5,
                "archetype": arch_name,
                "course_id": course_id,
                "onboarding": {
                    "prior_exposure": prior_exp,
                    "self_rated_understanding": self_rate,
                    "challenging_concept_ids": challenging,
                    "primary_objective": "Develop practical skills",
                    "target_proficiency": target_prof,
                    "explanation_preference": expl_pref,
                    "preferred_materials": ["Interactive exercises", "Diagrams"],
                    "tutor_assistance_preference": assist_pref,
                    "daily_time_commitment": daily_time,
                },
                "events": events,
            })
            idx += 1
    return {"students": students}

def _evt(sid, course_id, key_suffix, source, etype, modality, score, concepts, week, extra=None):
    ts = (BASE_TIME + timedelta(days=week * 7)).isoformat().replace("+00:00", "Z")
    return {
        "idempotency_key": f"seed_{sid}_{course_id}_{key_suffix}",
        "student_id": sid,
        "course_id": course_id,
        "source_team": source,
        "event_type": etype,
        "modality": modality,
        "occurred_at": ts,
        "normalized_score": score,
        "concept_attributions": [{"concept_id": c, "weight": round(1.0 / len(concepts), 4)} for c in concepts],
        "evidence": extra or {"summary": f"Seed {etype} at week {week}"},
    }

def _wad_events(sid, arch):
    if arch == "Prerequisite-Blocked":
        return [
            _evt(sid, "CS301_WAD", "w1_diag", "SEED_LOADER", "ONBOARDING_DIAGNOSTIC", "onboarding_diagnostic", 0.90, ["html_structure", "html_forms_inputs"], 1),
            _evt(sid, "CS301_WAD", "w2_html_q", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.94, ["html_forms_inputs"], 2),
            _evt(sid, "CS301_WAD", "w2_html", "PORTAL_UI", "ASSIGNMENT_GRADED", "assignment", 0.95, ["html_forms_inputs", "html_structure"], 2),
            _evt(sid, "CS301_WAD", "w3_css_q", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.88, ["css_selectors_box", "css_flexbox_grid"], 3),
            _evt(sid, "CS301_WAD", "w3_css", "PORTAL_UI", "PROJECT_REVIEWED", "project", 0.90, ["css_flexbox_grid"], 3),
            _evt(sid, "CS301_WAD", "w4_js1", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.85, ["js_syntax_types", "js_dom_events"], 4),
            _evt(sid, "CS301_WAD", "w4_sql_q", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.95, ["mysql_schema_crud"], 4),
            _evt(sid, "CS301_WAD", "w5_sql", "PORTAL_UI", "PROJECT_REVIEWED", "project", 0.96, ["mysql_schema_crud", "mysql_prepared_queries"], 5),
            _evt(sid, "CS301_WAD", "w5_sql_p", "PORTAL_UI", "ASSIGNMENT_GRADED", "assignment", 0.94, ["mysql_prepared_queries"], 5),
            _evt(sid, "CS301_WAD", "w6_php", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.42, ["php_input_sanitisation"], 6),
            _evt(sid, "CS301_WAD", "w7_svce", "TEAM_2_SVCE", "MISCONCEPTION_DETECTED", "diagnostic", 0.25, ["js_form_validation"], 7, {
                "misconception_code": "MISSING_PREVENT_DEFAULT",
                "severity": "HIGH",
                "is_recurring": True,
                "occurrences": 3,
                "summary": "Student validates email regex but omits event.preventDefault(), causing form reload."
            }),
            _evt(sid, "CS301_WAD", "w8_kcg", "TEAM_3_KCG", "TUTOR_CHECK_COMPLETED", "tutor_check", 0.72, ["js_form_validation"], 8, {
                "scaffolding_level": 2,
                "hints_used": 1,
                "summary": "Socratic session on DOM submit interception improved validation check."
            }),
        ]
    if arch == "Fast-Track":
        return [
            _evt(sid, "CS301_WAD", "w1_diag", "SEED_LOADER", "ONBOARDING_DIAGNOSTIC", "onboarding_diagnostic", 0.85, ["html_structure", "js_syntax_types"], 1),
            _evt(sid, "CS301_WAD", "w2_web", "PORTAL_UI", "PROJECT_REVIEWED", "project", 0.94, ["html_forms_inputs", "css_flexbox_grid"], 2),
            _evt(sid, "CS301_WAD", "w4_js", "PORTAL_UI", "ASSIGNMENT_GRADED", "assignment", 0.91, ["js_dom_events", "js_form_validation"], 4),
            _evt(sid, "CS301_WAD", "w6_php", "PORTAL_UI", "PROJECT_REVIEWED", "project", 0.92, ["php_input_sanitisation", "mysql_prepared_queries"], 6),
        ]
    if arch == "Retention-Decayed":
        return [
            _evt(sid, "CS301_WAD", "w1_diag", "SEED_LOADER", "ONBOARDING_DIAGNOSTIC", "onboarding_diagnostic", 0.52, ["html_structure", "js_syntax_types"], 1),
            _evt(sid, "CS301_WAD", "w2_html", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.82, ["html_forms_inputs"], 2),
            _evt(sid, "CS301_WAD", "w7_php", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.58, ["php_request_handling"], 7),
        ]
    return [
        _evt(sid, "CS301_WAD", "w1_diag", "SEED_LOADER", "ONBOARDING_DIAGNOSTIC", "onboarding_diagnostic", 0.65, ["html_structure", "css_selectors_box"], 1),
        _evt(sid, "CS301_WAD", "w3_ui", "PORTAL_UI", "ASSIGNMENT_GRADED", "assignment", 0.80, ["html_forms_inputs", "css_flexbox_grid"], 3),
        _evt(sid, "CS301_WAD", "w5_js", "PORTAL_UI", "QUIZ_SUBMITTED", "quiz", 0.76, ["js_dom_events", "js_form_validation"], 5),
        _evt(sid, "CS301_WAD", "w7_be", "PORTAL_UI", "PROJECT_REVIEWED", "project", 0.84, ["php_input_sanitisation", "mysql_prepared_queries"], 7),
    ]

def _rnm_events(sid, arch):
    if arch == "Fast-Track":
        return [
            _evt(sid, "CS302_RNM", "w1_diag", "SEED_LOADER", "ONBOARDING_DIAGNOSTIC", "onboarding_diagnostic", 0.84, ["react_jsx_components", "rn_core_components"], 1),
            _evt(sid, "CS302_RNM", "w4_react", "PORTAL_UI", "PROJECT_REVIEWED", "project", 0.90, ["react_props_state", "react_hooks_effects"], 4),
            _evt(sid, "CS302_RNM", "w7_rn", "PORTAL_UI", "PROJECT_REVIEWED", "project", 0.89, ["rn_stack_tab_navigation", "rn_async_storage_api"], 7),
        ]
    return [
        _evt(sid, "CS302_RNM", "w1_diag", "SEED_LOADER", "ONBOARDING_DIAGNOSTIC", "onboarding_diagnostic", 0.55, ["react_jsx_components", "rn_core_components"], 1),
        _evt(sid, "CS302_RNM", "w4_react", "PORTAL_UI", "ASSIGNMENT_GRADED", "assignment", 0.72, ["react_props_state"], 4),
        _evt(sid, "CS302_RNM", "w6_svce", "TEAM_2_SVCE", "MISCONCEPTION_DETECTED", "diagnostic", 0.40, ["react_hooks_effects"], 6, {
            "misconception_code": "MISSING_USEEFFECT_DEPS",
            "severity": "MEDIUM",
            "is_recurring": True,
            "occurrences": 2,
            "summary": "Omits dependency array in useEffect causing repeated API fetch loops."
        }),
    ]

if __name__ == "__main__":
    out = ROOT / "cohorts" / "synthetic_25_students.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_cohort(), indent=2), encoding="utf-8")
    print(f"Wrote {out}")
