"""
Team 3 acceptance tests. Each section names the requirement it covers in the Team 2 -> Team 3 guide (v1.0).
The model is always replaced by a stub or switched off, so results do not depend on a local Ollama server.
"""

import json
import re
from unittest.mock import AsyncMock

import pytest

from app.ai_tutor import templates
from app.ai_tutor.guardrails import UnusableReply, check_grounding, remove_claims, reveals_solution, withhold_solution
from app.ai_tutor.learner_policy import STRATEGIES, TutoringState
from app.ai_tutor.ollama_client import ollama_client
from app.ai_tutor.prompt_templates import build_error_explanation_prompt, build_hint_prompt
from app.ai_tutor.response_validator import gives_answer_away
from app.ai_tutor.schemas import PracticeOption, TutorContext
from app.content.assessment_items import TUTOR_PRACTICE_PREFIX, seed_assessment_items
from app.content.practice_drafts import PRACTICE_DRAFTS
from app.content.seed_data import seed_initial_content
from app.content.sql_activities import seed_sql_activities
from app.core.config import settings
from app.models.activity import Activity
from app.models.assessment_session import DiagnosisReview
from app.models.attempt import Attempt
from app.models.intervention import Intervention
from app.models.learner_skill_state import LearnerSkillState
from app.models.student import Student
from app.models.topic import Topic
from ml_models.course_topics import COURSE_TAXONOMY, MVP_CONCEPT_IDS

B = "/api/v1"
BAD_FORM = "<form><input id='email' type='email'></form>"  # validation error
GOOD_FORM = (
    '<form action="/register" method="post"><label for="email">Email</label>'
    '<input id="email" name="email" type="email" required><button type="submit">Register</button></form>'
)
BAD_CSS = ".navbar { padding: 1px; }"  # valid CSS that fails the checks


@pytest.fixture(autouse=True)
def model_switched_off(request, monkeypatch):
    """Fails like an unreachable server, without the ~2 s Windows takes to refuse a connection."""
    if "real_connection" not in request.fixturenames:
        down = {"success": False, "text": "", "error": "Ollama is unreachable", "is_unconfigured": False}
        monkeypatch.setattr(ollama_client, "generate_content", AsyncMock(return_value=down))


@pytest.fixture
def real_connection():
    """Lets the client really connect; conftest points it at a port where nothing listens."""


@pytest.fixture
def ai_practice(monkeypatch):
    monkeypatch.setattr(settings, "TUTOR_AI_PRACTICE", True)


@pytest.fixture
def course(db_session):
    seed_initial_content(db_session)
    seed_assessment_items(db_session)
    seed_sql_activities(db_session)
    db_session.add(Student(id=1, external_id="T3-1", full_name="Learner One", email="t3@example.com", is_active=True))
    db_session.commit()
    return db_session


@pytest.fixture
def model(monkeypatch):
    """Makes the language model reply with whatever text the test sets."""

    def reply(text):
        mock = AsyncMock(return_value={"success": True, "text": text, "error": None, "is_unconfigured": False})
        monkeypatch.setattr(ollama_client, "generate_content", mock)
        return mock

    return reply


def task(db, concept):
    return (
        db.query(Activity)
        .join(Topic)
        .filter(Topic.code == concept, Activity.activity_type == "coding_exercise")
        .order_by(Activity.id)
        .first()
    )


def tutor(client, path, **body):
    res = client.post(f"{B}/tutoring/{path}", json={"student_id": 1, **body})
    assert res.status_code == 200, res.text
    assert set(res.json()) == {"success", "message", "data", "error", "timestamp"}
    return res.json()["data"]


def submit(client, activity, code, language="css"):
    res = client.post(f"{B}/execution/submit", json={"learner_id": 1, "problem_id": activity.id, "code": code, "language": language})
    assert res.status_code == 200, res.text
    return res.json()["data"]


def fail_quietly(db, activity, times):
    """Failed attempts without code, so only their number matters."""
    for _ in range(times):
        db.add(Attempt(student_id=1, activity_id=activity.id, is_correct=False, score=0.0))
        db.commit()


def logs(db):
    return db.query(Intervention).order_by(Intervention.id).all()


# ---------------------------------------------------------------- FR-01, GB-03: levels

def test_l0_gives_no_help_and_leaves_the_first_attempt_independent(client, course):
    activity = task(course, "html_forms")
    hint = tutor(client, "hint", activity_id=activity.id, current_code="", scaffold_level=5)
    assert hint["scaffold_level"] == 0 and hint["metadata"]["allowed_level"] == 0
    assert logs(course) == []
    assert submit(client, activity, GOOD_FORM, "html")["is_passed"]
    assert course.query(Attempt).one().was_assisted is False


def test_help_level_follows_team2_rule_and_is_never_exceeded(client, course):
    activity = task(course, "css_flexbox")
    seen = []
    for _ in range(4):
        submit(client, activity, BAD_CSS)
        seen.append(tutor(client, "hint", activity_id=activity.id, current_code=BAD_CSS, scaffold_level=5)["scaffold_level"])
    assert seen[:3] == [1, 2, 3]
    assert seen[3] == 5  # low mastery, four failures, and earlier help did not work


def test_l5_needs_low_mastery(client, course):
    activity = task(course, "css_flexbox")
    course.add(LearnerSkillState(student_id=1, topic_id=activity.topic_id, p_known=0.75))
    fail_quietly(course, activity, 5)
    assert tutor(client, "hint", activity_id=activity.id, current_code=BAD_CSS, scaffold_level=5)["scaffold_level"] == 1


def test_a_lower_level_can_be_asked_for_and_syntax_errors_open_l2(client, course):
    activity = task(course, "html_forms")
    submit(client, activity, BAD_FORM, "html")
    assert tutor(client, "hint", activity_id=activity.id, current_code=BAD_FORM)["scaffold_level"] == 2
    assert tutor(client, "hint", activity_id=activity.id, current_code=BAD_FORM, scaffold_level=1)["scaffold_level"] == 1


def test_older_scaffold_route_cannot_skip_levels(client, course):
    activity = task(course, "css_flexbox")
    res = client.post(f"{B}/tutoring/scaffold", json={"learner_id": 1, "problem_id": activity.id, "current_code": "", "requested_level": 4})
    assert res.json()["data"]["level"] == 0


# ---------------------------------------------------------------- FR-01 to FR-04, FR-07: every ability, model off

@pytest.mark.parametrize("concept", MVP_CONCEPT_IDS)
def test_all_four_abilities_work_offline_and_are_logged(client, course, concept):
    activity = task(course, concept)
    fail_quietly(course, activity, 2)
    name = COURSE_TAXONOMY.get(concept).display_name

    hint = tutor(client, "hint", activity_id=activity.id, current_code="x")
    error = tutor(client, "explain-error", activity_id=activity.id, code="x", runtime_error="TypeError: something broke")
    idea = tutor(client, "simplify-concept", concept_name=concept)
    practice = tutor(client, "practice-questions", target_concept=concept, count=2)

    assert all(r["is_fallback"] and r["fallback_reason"] for r in (hint, error, idea, practice))
    assert name in idea["content"] and "```" in idea["content"]
    assert len(practice["questions"]) == 2
    assert {q["target_skill"] for q in practice["questions"]} == {concept}
    for reply in (hint, error, idea):
        assert reply["content"].count("Next step:") == 1
        assert reply["metadata"]["logged"] is True

    rows = logs(course)
    assert [r.intervention_type for r in rows] == ["hint", "error_explanation", "concept_explanation", "practice_set"]
    assert [r.scaffolding_tier for r in rows] == [2, 2, 1, 0]
    for r in rows:  # GB-01 fields
        assert r.student_id == 1 and r.topic.code == concept and r.created_at and r.hint_content
        assert r.trigger_reason.startswith(f"{concept}: ") and r.is_llm_generated is False


@pytest.mark.parametrize("concept", COURSE_TAXONOMY.list_ids())
def test_every_concept_has_an_offline_explanation_and_practice(client, course, concept):
    assert tutor(client, "simplify-concept", concept_name=concept)["metadata"]["concept_id"] == concept
    assert tutor(client, "practice-questions", target_concept=concept)["questions"]


def test_fallback_with_a_real_refused_connection(client, course, real_connection):
    reply = tutor(client, "simplify-concept", concept_name="css_flexbox")
    assert reply["is_fallback"] is True and "unreachable" in reply["fallback_reason"]


def test_model_reply_is_used_and_marked_as_generated(client, course, model):
    activity = task(course, "css_flexbox")
    fail_quietly(course, activity, 2)
    model("Look at which axis `align-items` works on.\n\nNext step: Change one alignment value and look at the preview.")
    hint = tutor(client, "hint", activity_id=activity.id, current_code=BAD_CSS)
    assert hint["is_fallback"] is False and logs(course)[-1].is_llm_generated is True
    assert hint["actionable_next_step"] == "Change one alignment value and look at the preview."


def test_next_step_written_as_a_heading_is_not_repeated(client, course, model):
    model("Events travel upwards from the button to its parents.\n\n### Next Step\n\nAdd a listener to both elements.")
    reply = tutor(client, "simplify-concept", concept_name="event_handling")
    assert reply["content"].lower().count("next step") == 1
    assert reply["actionable_next_step"] == "Add a listener to both elements."


def test_health_is_public_and_reports_the_model(client):
    data = client.get(f"{B}/tutoring/health").json()["data"]
    assert data["orchestrator_status"] == "ready" and data["llm"]["status"] == "offline"


# ---------------------------------------------------------------- FR-06, rule 3: no full solution below L5

def _dressings(solution):
    yield f"Here you go:\n```\n{solution}\n```\nDone."
    yield f"Just write this: {solution}"
    yield f"Here you go:\n```html\n<!DOCTYPE html>\n<html><body>\n{solution}"  # cut off before it closes
    yield "Sure!\n```js\n" + solution.replace('"', "'").replace("  ", "\t") + "\n```\n// TODO"


@pytest.mark.parametrize("concept", [*MVP_CONCEPT_IDS, "databases_sql"])
def test_model_cannot_leak_the_solution_below_l5(concept, course):
    activity = task(course, concept)
    solution, starter = activity.solution_reference, activity.starter_template
    squash = lambda s: re.sub(r"\s+", "", s).replace('"', "'")  # noqa: E731
    for level in range(1, 5):
        for reply in _dressings(solution):
            try:
                shown = withhold_solution(reply, level, solution, starter)
            except UnusableReply:
                continue
            assert squash(solution) not in squash(shown), (level, reply)


def test_real_model_plan_with_unlabelled_code_is_trimmed(course):
    """Shortened from a deephat reply at L3: most of the solution, in a block with no language label."""
    activity = task(course, "css_flexbox")
    reply = (
        "Here is a blueprint:\n1. Make the bar a flex container.\n"
        "```\n.navbar {\n  display: flex;\n  flex-direction: row;\n  justify-content: space-between;\n  padding: 12px 16px;\n}\n```\n"
        "2. Then line the items up."
    )
    shown = withhold_solution(reply, 3, activity.solution_reference, activity.starter_template)
    assert "space-between" not in shown and "2. Then line the items up." in shown
    plan = "Follow this plan for the task:\n```\n1. make the parent flexible\n2. pick the axis\n3. spread the items\n4. line them up\n```"
    assert withhold_solution(plan, 3) == plan


def test_real_model_cannot_hand_back_the_corrected_line():
    """From a deephat error explanation."""
    mine = "document.getElementById('#status-banner').textContent = msg;"
    fixed = "document.getElementById('status-banner').textContent = msg;"
    text = "Use the id without the hash sign when you call getElementById.\n```\n{}\n```"
    assert fixed not in withhold_solution(text.format(fixed), 2, student_code=mine)
    assert mine in withhold_solution(text.format(mine), 2, student_code=mine)  # quoting their own line is fine


def test_leaked_solution_is_replaced_by_a_template_through_the_api(client, course, model):
    activity = task(course, "css_flexbox")
    fail_quietly(course, activity, 3)
    model(f"```css\n{activity.solution_reference}\n```")
    hint = tutor(client, "hint", activity_id=activity.id, current_code=activity.starter_template, scaffold_level=4)
    assert hint["is_fallback"] is True and "full solution" in hint["fallback_reason"]
    assert "space-between" not in hint["content"]


@pytest.mark.parametrize("state", STRATEGIES)
def test_builtin_hints_never_contain_a_solution_or_pass_the_checks(client, course, state):
    for concept in MVP_CONCEPT_IDS:
        activity = task(course, concept)
        for level in range(1, 5):
            text = templates.hint(concept, level, TutoringState(state), [], activity.starter_template, activity.solution_reference)
            assert not reveals_solution(text, activity.solution_reference, activity.starter_template), (concept, level)
            language = {"html_forms": "html", "css_flexbox": "css"}.get(concept)
            for block in re.findall(r"```\w*\n(.*?)```", text, re.DOTALL):
                if language and level < 4:
                    run = client.post(f"{B}/execution/run", json={"learner_id": 1, "problem_id": activity.id, "code": block, "language": language})
                    assert run.json()["data"]["is_passed"] is False


def test_l5_shows_the_worked_solution(client, course):
    activity = task(course, "css_flexbox")
    for _ in range(4):
        submit(client, activity, BAD_CSS)
        hint = tutor(client, "hint", activity_id=activity.id, current_code=BAD_CSS)
    assert hint["scaffold_level"] == 5 and "justify-content: space-between" in hint["content"]


# ---------------------------------------------------------------- FR-05: teaching follows the diagnosis state

def test_state_comes_from_the_report_and_dismissed_findings_are_ignored(client, course):
    html, css = task(course, "html_forms"), task(course, "css_flexbox")
    code = "<img src='a.png'>"
    for activity in (html, css):
        submit(client, activity, code, "html")
        submit(client, activity, code, "html")
    report = client.get(f"{B}/learners/1/report").json()["data"]
    finding = next(e for e in report["errors"] if e["diagnosis_state"] == "POSSIBLE_MISCONCEPTION")

    ask = lambda: tutor(client, "simplify-concept", concept_name=finding["concept_id"])["metadata"]["diagnosis_state"]  # noqa: E731
    assert ask() == "POSSIBLE_MISCONCEPTION"
    for e in report["errors"]:
        course.add(DiagnosisReview(student_id=1, rule_code=e["rule_code"], decision="DISMISSED"))
    course.commit()
    assert ask() == "KNOWLEDGE_GAP"


def test_each_state_changes_the_help():
    texts = {s: templates.hint("event_handling", 2, TutoringState(s, prerequisites=["DOM Manipulation"])) for s in STRATEGIES}
    assert len(set(texts.values())) == len(STRATEGIES)
    assert "DOM Manipulation" in texts["KNOWLEDGE_GAP"] and "Compare" in texts["POSSIBLE_MISCONCEPTION"]


# ---------------------------------------------------------------- GB-02: assisted attempts

def test_quiz_answer_after_an_explanation_is_assisted_until_solved(client, course):
    q = course.query(Activity).filter(Activity.slug == "q-flex-cross-axis").one()
    answer = lambda choice: client.post(f"{B}/attempts", json={"learner_id": 1, "activity_id": q.id, "answer": {"selected": [choice]}})  # noqa: E731
    tutor(client, "simplify-concept", concept_name="css_flexbox")
    for choice in ("a", "b", "b"):  # wrong, right, right again
        assert answer(choice).status_code == 200
    flags = [(a.was_assisted, a.scaffolding_level_accessed) for a in course.query(Attempt).order_by(Attempt.id)]
    assert flags == [(True, 1), (True, 1), (False, 0)]


def test_code_submission_after_a_hint_is_assisted_with_the_level_used(client, course):
    activity = task(course, "css_flexbox")
    for _ in range(2):
        submit(client, activity, BAD_CSS)
    tutor(client, "hint", activity_id=activity.id, current_code=BAD_CSS)
    assert submit(client, activity, activity.solution_reference)["is_passed"]
    flags = [(a.was_assisted, a.scaffolding_level_accessed) for a in course.query(Attempt).order_by(Attempt.id)]
    assert flags == [(False, 0), (False, 0), (True, 2)]


def test_help_on_one_task_also_covers_a_sibling_task_but_not_another_concept(client, course):
    fail_quietly(course, task(course, "css_flexbox"), 2)
    tutor(client, "hint", activity_id=task(course, "css_flexbox").id, current_code=BAD_CSS)
    for slug in ("q-flex-cross-axis", "q-js-typeof-null"):
        q = course.query(Activity).filter(Activity.slug == slug).one()
        client.post(f"{B}/attempts", json={"learner_id": 1, "activity_id": q.id, "answer": {"selected": ["b"]}})
    flags = [a.was_assisted for a in course.query(Attempt).order_by(Attempt.id)][-2:]
    assert flags == [True, False]


def test_assisted_success_alone_never_reaches_strong(client, course):
    q = course.query(Activity).filter(Activity.slug == "q-flex-cross-axis").one()
    for _ in range(8):
        tutor(client, "simplify-concept", concept_name="css_flexbox")
        client.post(f"{B}/attempts", json={"learner_id": 1, "activity_id": q.id, "answer": {"selected": ["b"]}})
    concept = next(c for c in client.get(f"{B}/learners/1/report").json()["data"]["concepts"] if c["concept_id"] == "css_flexbox")
    assert concept["estimated_mastery"] >= 0.85 and concept["independent_successes"] == 0
    assert concept["diagnosis_state"] != "STRONG"


# ---------------------------------------------------------------- GB-04: practice goes through the normal attempt path

GENERATED = {
    "questions": [
        {
            "prompt": "Which value stacks flex items vertically?",
            "options": [{"id": "A", "text": "row"}, {"id": "B", "text": "column"}, {"id": "C", "text": "wrap"}],
            "correct_option_id": "B",
            "explanation": "column turns the main axis.",
        }
    ]
}


def test_practice_uses_only_reviewed_questions_by_default(client, course, model):
    asked = model(json.dumps(GENERATED))
    practice = tutor(client, "practice-questions", target_concept="css_flexbox", count=3)
    assert asked.await_count == 0
    assert practice["is_fallback"] is True and "reviewed" in practice["fallback_reason"]
    assert [q["source"] for q in practice["questions"]] == ["question_bank"] * 3
    assert course.query(Activity).filter(Activity.slug.like(f"{TUTOR_PRACTICE_PREFIX}%")).count() == 0


def test_generated_practice_hides_the_key_is_graded_by_the_server_and_stays_out_of_the_catalogue(client, course, model, ai_practice):
    model(json.dumps(GENERATED))
    practice = tutor(client, "practice-questions", target_concept="css_flexbox", count=1)
    q = practice["questions"][0]
    assert practice["is_fallback"] is False and q["source"] == "tutor_model"
    assert q["correct_option_id"] is None and q["explanation"] == ""

    res = client.post(f"{B}/attempts", json={"learner_id": 1, "activity_id": q["activity_id"], "answer": {"selected": ["B"]}})
    assert res.json()["data"]["correct"] is True
    attempt, state = course.query(Attempt).one(), course.query(LearnerSkillState).one()
    assert attempt.was_assisted is False and state.total_attempts == 1 and state.p_known > 0.2

    assert not any(p["slug"].startswith(TUTOR_PRACTICE_PREFIX) for p in client.get(f"{B}/problems").json()["data"])
    topics = client.get(f"{B}/courses/web_mobile_app_dev/topics").json()["data"]["topics"]
    assert all(q["activity_id"] not in t["activity_ids"] for t in topics)


@pytest.mark.parametrize(
    "broken",
    [
        {"correct_option_id": None},
        {"correct_option_id": "Z"},
        {"options": [{"id": "B", "text": "same"}, {"id": "C", "text": "same"}]},
        {"options": [{"id": "B", "text": "x"}, {"id": "B", "text": "y"}]},
        {"prompt": ""},
        {"sample_code_snippet": ".list { flex-direction: column; }"},  # shows the answer
    ],
)
def test_generated_question_with_an_unsafe_key_is_never_used(client, course, model, ai_practice, broken):
    model(json.dumps({"questions": [{**GENERATED["questions"][0], **broken}]}))
    practice = tutor(client, "practice-questions", target_concept="css_flexbox")
    assert practice["is_fallback"] is True and practice["questions"][0]["source"] == "question_bank"
    assert "No usable question" in practice["fallback_reason"]


@pytest.mark.parametrize(
    "snippet, texts, given_away",
    [  # the first four were written by deephat
        ("display: flex; flex-direction: row;", ["flex-direction: row;", "flex-direction: vertical;", "flex-direction: column;"], True),
        ("display: flex; align-items: center;", ["align-items", "justify-content", "flex-direction"], True),
        ("flex-direction: row;", ["The 'flex-direction' property", "The 'flex-wrap' property", "The 'align-items' property"], True),
        ("flex-wrap: nowrap;", ["nowrap", "wrap", "wrap-reverse"], True),
        (".a { flex-direction: column; }", ["vertical", "horizontal", "diagonal"], False),
        ("a { align-items: center; justify-content: end; }", ["align-items", "justify-content", "order"], False),
    ],
)
def test_question_that_shows_its_own_answer_is_spotted(snippet, texts, given_away):
    options = [PracticeOption(id=str(i), text=t) for i, t in enumerate(texts)]
    assert gives_answer_away(options, "0", f"Which one is it?\n{snippet}") is given_away


def test_drafts_are_well_formed_and_cover_every_concept_without_questions():
    covered = {q["topic_code"] for q in PRACTICE_DRAFTS}
    assert covered == set(COURSE_TAXONOMY.list_ids()) - set(MVP_CONCEPT_IDS)
    assert len({q["slug"] for q in PRACTICE_DRAFTS}) == len(PRACTICE_DRAFTS) == 24
    for q in PRACTICE_DRAFTS:
        options = [PracticeOption(**o) for o in q["options"]]
        assert len({o.text for o in options}) == 4 and q["correct"][0] in {o.id for o in options}
        assert not gives_answer_away(options, q["correct"][0], q["prompt"]), q["slug"]


def test_a_draft_reaches_learners_only_after_a_reviewer_signs_it(client, course, monkeypatch):
    draft = next(q for q in PRACTICE_DRAFTS if q["topic_code"] == "databases_sql")
    monkeypatch.setitem(draft, "reviewed_by", "")
    seed_assessment_items(course)
    assert course.query(Activity).filter(Activity.slug == draft["slug"]).count() == 0

    monkeypatch.setitem(draft, "reviewed_by", "A Reviewer")
    seed_assessment_items(course)
    q = tutor(client, "practice-questions", target_concept="databases_sql")["questions"][0]
    assert q["question_id"] == draft["slug"] and q["target_skill"] == "databases_sql"


def test_practice_follows_next_priorities(client, course):
    activity = task(course, "event_handling")
    for _ in range(2):
        submit(client, activity, "const a = 1;", "javascript")
    report = client.get(f"{B}/learners/1/report").json()["data"]
    assert [p["topic_code"] for p in report["next_priorities"]] == ["event_handling"]
    practice = tutor(client, "practice-questions", count=2)
    assert practice["target_concepts"] == ["event_handling"] and "next priorities" in practice["selection_reason"]


# ---------------------------------------------------------------- FR-02, rule 4: grounding

def test_explanation_cites_the_real_error_and_rule(client, course, model):
    error = "TypeError: Cannot read properties of null (reading 'textContent')"
    request = dict(activity_id=task(course, "dom_manipulation").id, code="document.getElementById('#x').textContent = 'a';", runtime_error=error)
    offline = tutor(client, "explain-error", **request)
    model("The lookup found nothing, so there was no element to change.")
    online = tutor(client, "explain-error", **request)
    for reply in (offline, online):
        assert error in reply["content"] and "DOM_SELECTOR_ERROR" in reply["content"]
        assert "DOM_SELECTOR_ERROR" in reply["metadata"]["rule_codes"]
    assert (offline["is_fallback"], online["is_fallback"]) == (True, False)


def test_reply_naming_an_undetected_rule_is_rejected(client, course, model):
    model("This is SQL_UNSAFE_CONCATENATION, so check your database query.")
    reply = tutor(client, "explain-error", activity_id=task(course, "dom_manipulation").id, code="let a", runtime_error="x is null")
    assert reply["is_fallback"] is True and "SQL_UNSAFE_CONCATENATION" not in reply["content"]
    with pytest.raises(UnusableReply):
        check_grounding("See CSS_FLEXBOX_AXIS", ["HTML_MISSING_LABEL"])


def test_no_error_means_nothing_to_explain_and_nothing_logged(client, course):
    reply = tutor(client, "explain-error", activity_id=task(course, "html_forms").id, code="<form></form>")
    assert reply["scaffold_level"] == 0 and logs(course) == []


# ---------------------------------------------------------------- rules 1, 2, 5, 6, 7

@pytest.mark.parametrize(
    "claim",
    [
        "You are 72% likely to know this.",
        "Your mastery is 0.31 right now.",
        "Your code is now completely correct.",
        "You have passed this task!",
        "I would score this 8 out of 10.",
    ],
)
def test_grading_and_mastery_claims_are_removed(claim):
    keep = "Set `width: 100%` on the panel. If your code is correct, the preview will show two columns."
    assert remove_claims(f"{claim} {keep}") == keep
    with pytest.raises(UnusableReply):
        remove_claims(claim)


def test_misconceptions_are_only_ever_possible():
    assert "a possible misconception" in remove_claims("This looks like a confirmed misconception about the flex axes.")


def test_prompts_carry_no_identity_or_mastery_number():
    ctx = TutorContext(student_id=987654, estimated_mastery={"css_flexbox": 0.4321}, reference_solution="SECRET-SOLUTION", current_code="x" * 20000)
    for prompt in (build_hint_prompt(ctx), build_error_explanation_prompt(ctx, runtime_error="boom")):
        assert not any(s in prompt for s in ("987654", "0.43", "SECRET-SOLUTION"))
        assert len(prompt) < 10000


def test_tutor_calls_never_change_mastery(client, course):
    activity = task(course, "css_flexbox")
    submit(client, activity, BAD_CSS)
    before = client.get(f"{B}/learners/1/mastery").json()["data"]
    tutor(client, "hint", activity_id=activity.id, current_code=BAD_CSS)
    tutor(client, "simplify-concept", concept_name="css_flexbox")
    tutor(client, "practice-questions", target_concept="css_flexbox")
    assert client.get(f"{B}/learners/1/mastery").json()["data"] == before


def test_help_is_withheld_when_it_cannot_be_logged(client, course, monkeypatch):
    def broken_commit():
        raise RuntimeError("disk full")

    monkeypatch.setattr(course, "commit", broken_commit)
    res = client.post(f"{B}/tutoring/simplify-concept", json={"student_id": 1, "concept_name": "css_flexbox"})
    assert res.status_code == 503 and res.json()["data"] is None


def test_requests_that_match_no_concept_are_refused_not_misfiled(client, course):
    res = client.post(f"{B}/tutoring/simplify-concept", json={"student_id": 1, "concept_name": "photosynthesis"})
    assert res.status_code == 422 and logs(course) == []


@pytest.mark.auth
def test_tutor_only_serves_the_signed_in_learner(client, course):
    def register(sid):
        body = {"student_id": sid, "full_name": "T", "email": f"{sid}@example.com", "password": "correct-horse"}
        data = client.post(f"{B}/auth/register", json=body).json()["data"]
        return data["learner"]["id"], {"Authorization": f"Bearer {data['token']}"}

    (_, mine), (other, _) = register("AA1"), register("BB2")
    calls = {
        "hint": {"activity_id": 1, "current_code": ""},
        "explain-error": {"activity_id": 1, "code": "x", "runtime_error": "e"},
        "simplify-concept": {"concept_name": "css_flexbox"},
        "practice-questions": {"target_concept": "css_flexbox"},
    }
    for path, body in calls.items():
        payload = {"student_id": other, **body}
        assert client.post(f"{B}/tutoring/{path}", json=payload).status_code == 401
        assert client.post(f"{B}/tutoring/{path}", json=payload, headers=mine).status_code == 403
    assert client.get(f"{B}/tutoring/observations?student_id={other}", headers=mine).status_code == 403
    assert client.get(f"{B}/tutoring/health").status_code == 200
    assert logs(course) == []


# ---------------------------------------------------------------- GB-05

def test_repeated_requests_are_reported_until_the_learner_succeeds(client, course):
    for _ in range(3):
        tutor(client, "simplify-concept", concept_name="css_flexbox")
    mine = client.get(f"{B}/tutoring/observations?student_id=1").json()["data"]
    assert [(o["concept_id"], o["help_requests"], o["repeated_requests"]) for o in mine] == [("css_flexbox", 3, True)]
    assert client.get(f"{B}/faculty/tutor-observations").json()["data"] == mine

    q = course.query(Activity).filter(Activity.slug == "q-flex-cross-axis").one()
    client.post(f"{B}/attempts", json={"learner_id": 1, "activity_id": q.id, "answer": {"selected": ["b"]}})
    after = client.get(f"{B}/tutoring/observations?student_id=1").json()["data"][0]
    assert after["solved_since_help"] is True and after["repeated_requests"] is False
