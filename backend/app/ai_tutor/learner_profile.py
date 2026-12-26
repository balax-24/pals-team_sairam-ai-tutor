"""
Link to Team 1's learner profile service (`learner-profile/`). Off unless LEARNER_PROFILE_URL is set.

Reading: onboarding preferences shape how the tutor explains, and weak areas suggest what to practise first.
They never change the help level, which stays with Team 2's rules.
Sending: each marked attempt is sent once, in the background. Whatever could not be sent goes with the next one.

A learner is matched by student ID, so the same ID must be used in both systems.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import logger
from app.models.activity import Activity
from app.models.attempt import Attempt
from app.models.profile_sync import ProfileSync
from app.models.student import Student
from app.models.topic import Topic

COURSE_ID = "CS301_WAD"

# Tandem concept -> Team 1 concept. Concepts with no close match in Team 1's course are left out and not sent.
CONCEPT_MAP: Dict[str, str] = {
    "html_semantics": "html_structure",
    "html_forms": "html_forms_inputs",
    "css_box_model_selectors": "css_selectors_box",
    "css_flexbox": "css_flexbox_grid",
    "css_grid_responsive": "css_flexbox_grid",
    "responsive_design": "css_responsive_media",
    "js_variables_functions": "js_syntax_types",
    "js_control_flow_arrays": "js_syntax_types",
    "dom_manipulation": "js_dom_events",
    "event_handling": "js_dom_events",
    "form_validation": "js_form_validation",
    "async_js_rest_apis": "js_async_fetch",
    "databases_sql": "mysql_schema_crud",
}
_FROM_PROFILE: Dict[str, str] = {}
for _ours, _theirs in CONCEPT_MAP.items():
    _FROM_PROFILE.setdefault(_theirs, _ours)

# Only these known answers reach a prompt.
_EXPLAIN = {
    "Step-by-step": "They like step-by-step explanations: go in small, ordered steps.",
    "Real-world examples": "They like real-world examples: start from an everyday situation.",
    "Theory first": "They like theory first: state the idea, then illustrate it.",
    "Practical demonstrations": "They like practical demonstrations: start from something they can try, then explain it.",
}
_EXPOSURE = {
    "Never": "They are new to this subject: explain each technical word.",
    "Practical experience": "They have practical experience: keep the basics short.",
}

READ_TIMEOUT = 1.5
SEND_TIMEOUT = 10.0
CACHE_SECONDS = 30.0
RETRY_AFTER = 30.0
MAX_PER_RUN = 200


class FocusConcept(BaseModel):
    name: str
    concept_id: Optional[str] = Field(default=None, description="Matching tutor concept, if there is one")


class LearnerProfile(BaseModel):
    status: str = Field(description="off, unavailable, missing or found")
    explanation_preference: Optional[str] = None
    prior_exposure: Optional[str] = None
    focus: List[FocusConcept] = Field(default_factory=list)
    blocked_by: Dict[str, str] = Field(default_factory=dict, exclude=True)  # Team 1 concept -> prerequisite to revisit

    def prompt_notes(self, concept_id: str) -> List[str]:
        notes = [_EXPLAIN.get(self.explanation_preference or ""), _EXPOSURE.get(self.prior_exposure or "")]
        prerequisite = self.blocked_by.get(CONCEPT_MAP.get(concept_id, ""))
        if prerequisite:
            notes.append(f"An earlier concept, {prerequisite}, still needs work. Link back to it if it helps.")
        return [n for n in notes if n]

    def practice_concepts(self) -> List[str]:
        return [f.concept_id for f in self.focus if f.concept_id]


OFF = LearnerProfile(status="off")

_cache: Dict[str, Tuple[float, LearnerProfile]] = {}
_offline_until = 0.0


def _url(path: str) -> str:
    return f"{settings.LEARNER_PROFILE_URL.rstrip('/')}/api/v1{path}"


def _headers() -> Dict[str, str]:
    return {"X-API-Key": settings.LEARNER_PROFILE_KEY} if settings.LEARNER_PROFILE_KEY else {}


# ---------------------------------------------------------------- reading


async def load_profile(db: Optional[Session], student_id: int) -> LearnerProfile:
    """The learner's profile. Any failure returns a status instead of raising, so the tutor always carries on."""
    global _offline_until
    if not settings.LEARNER_PROFILE_URL or db is None:
        return OFF
    student = db.get(Student, student_id)
    if student is None:
        return LearnerProfile(status="missing")
    now = time.monotonic()
    saved = _cache.get(student.external_id)
    if saved and saved[0] > now:
        return saved[1]
    if now < _offline_until:
        return LearnerProfile(status="unavailable")
    try:
        async with httpx.AsyncClient(timeout=READ_TIMEOUT, headers=_headers()) as client:
            reply = await client.get(
                _url(f"/students/{student.external_id}/context-bundle"), params={"course_id": COURSE_ID, "view": "tutor"}
            )
        if reply.status_code == 404:
            profile = LearnerProfile(status="missing")
        else:
            reply.raise_for_status()
            profile = _read(reply.json())
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
        refused = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403)
        logger.warning("Learner profile refused the key: check LEARNER_PROFILE_KEY" if refused else f"Learner profile not available: {type(exc).__name__}")
        _offline_until = now + RETRY_AFTER
        return LearnerProfile(status="unavailable")
    _cache[student.external_id] = (now + CACHE_SECONDS, profile)
    return profile


def _read(bundle: Dict[str, Any]) -> LearnerProfile:
    onboarding = bundle["student"].get("onboarding") or {}
    states = {s["concept_id"]: s for s in bundle["mastery_states"]}

    def name(concept_id: str) -> str:
        return states[concept_id]["name"] if concept_id in states else concept_id

    return LearnerProfile(
        status="found",
        explanation_preference=onboarding.get("explanation_preference"),
        prior_exposure=onboarding.get("prior_exposure"),
        focus=[FocusConcept(name=name(c), concept_id=_FROM_PROFILE.get(c)) for c in bundle["recommended_focus_concepts"]],
        blocked_by={
            c: name(s["blocking_prereq"]) for c, s in states.items() if s.get("prereq_blocked") and s.get("blocking_prereq")
        },
    )


# ---------------------------------------------------------------- sending

# One worker, so a learner's results always arrive in order.
_sender = ThreadPoolExecutor(max_workers=1, thread_name_prefix="learner-profile")


def share_results(db: Session, student_id: int) -> None:
    """Call after an attempt is committed. Returns at once; marking never waits for the profile service."""
    if settings.LEARNER_PROFILE_URL:
        _sender.submit(_share_safely, db.get_bind(), student_id)


def _share_safely(bind: Any, student_id: int) -> None:
    try:
        send_results(bind, student_id)
    except Exception as exc:
        logger.warning(f"Results not sent to the learner profile, will retry with the next one: {type(exc).__name__}: {exc}")


def send_results(bind: Any, student_id: int) -> int:
    """Send every attempt of this learner that has not been sent, oldest first. Returns how many were accepted."""
    accepted = 0
    with Session(bind=bind) as db, httpx.Client(timeout=SEND_TIMEOUT, headers=_headers()) as client:
        student = db.get(Student, student_id)
        rows = (
            db.query(Attempt, Activity, Topic.code)
            .join(Activity, Attempt.activity_id == Activity.id)
            .join(Topic, Activity.topic_id == Topic.id)
            .outerjoin(ProfileSync, ProfileSync.attempt_id == Attempt.id)
            .filter(Attempt.student_id == student_id, ProfileSync.attempt_id.is_(None), Topic.code.in_(CONCEPT_MAP))
            .order_by(Attempt.id)
            .limit(MAX_PER_RUN)
            .all()
        )
        for attempt, activity, concept_id in rows:
            event = _event(student, attempt, activity, concept_id)
            reply = client.post(_url("/events"), json=event)
            if reply.status_code == 404:
                _create_student(client, student)
                reply = client.post(_url("/events"), json=event)
            if reply.status_code in (401, 403, 404, 429) or reply.status_code >= 500:  # may work later, so keep it
                reply.raise_for_status()
            if reply.is_error:  # the service will never take this one, so do not let it block the rest
                logger.warning(f"Learner profile refused attempt {attempt.id}: HTTP {reply.status_code}")
            db.add(ProfileSync(attempt_id=attempt.id, accepted=reply.is_success))
            db.commit()
            accepted += reply.is_success
        _cache.pop(student.external_id, None)
    return accepted


def _event(student: Student, attempt: Attempt, activity: Activity, concept_id: str) -> Dict[str, Any]:
    at = attempt.completed_at or attempt.started_at
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    is_code = bool(attempt.code_submissions)
    return {
        # The time keeps keys unique if the tutor's database is reset and attempt numbers start again.
        "idempotency_key": f"tandem:{student.external_id}:{attempt.id}:{int(at.timestamp() * 1000)}",
        "student_id": student.external_id,
        "course_id": COURSE_ID,
        "source_team": "TEAM_2_SVCE",  # Team 2's platform did the marking
        "event_type": "CODE_SUBMITTED" if is_code else "QUESTION_ANSWERED",
        "modality": "lab" if is_code else "quiz",
        "occurred_at": at.isoformat(),
        "normalized_score": max(0.0, min(1.0, attempt.score / 100)),
        "concept_attributions": [{"concept_id": CONCEPT_MAP[concept_id], "weight": 1.0}],
        "evidence": {
            "assisted": attempt.was_assisted,
            "help_level": attempt.scaffolding_level_accessed,
            "activity": activity.title,
            "tandem_concept": concept_id,
            "sent_by": "AI_TUTOR",
        },
    }


def _create_student(client: httpx.Client, student: Student) -> None:
    reply = client.post(
        _url("/students"),
        json={
            "student_id": student.external_id,
            "full_name": student.full_name,
            "program": "Not provided",
            "course_ids": [COURSE_ID],
            "learning_background": {"created_by": "AI_TUTOR", "note": "Programme, year and semester were not provided."},
        },
    )
    if reply.status_code != 409:
        reply.raise_for_status()
