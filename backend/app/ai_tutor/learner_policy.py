"""
What the tutor may do for this learner, right now.

Read-only over Team 2's outputs. Three questions are answered here and nowhere else:
1. Which diagnosis state is the concept in, and what kind of teaching does it call for (guide, section 8)?
2. What is the strongest help level the learner may receive (FR-01)?
3. Does an attempt count as assisted (GB-02)?
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.intelligence.intervention import intervention_selector
from app.intelligence.misconceptions import MisconceptionRecord, MisconceptionStatus
from app.models.activity import Activity
from app.models.attempt import Attempt
from app.models.code_submission import CodeSubmission
from app.models.intervention import Intervention
from app.schemas.report import ErrorFinding, KnowledgeGapReport
from app.services.report_service import build_report
from ml_models.course_topics import COURSE_TAXONOMY

DEFAULT_MASTERY = 0.20
GAP_BELOW = 0.50


@dataclass(frozen=True)
class Strategy:
    name: str
    opening: str  # said to the learner
    instruction: str  # given to the language model


STRATEGIES: Dict[str, Strategy] = {
    "INSUFFICIENT_EVIDENCE": Strategy(
        "Light encouragement",
        "It is early days on this concept, so here is a light nudge.",
        "Encourage another attempt and keep the help light.",
    ),
    "POSSIBLE_MISCONCEPTION": Strategy(
        "Contrasting example",
        "The same slip has shown up on more than one task, so it is worth looking at the idea behind it.",
        "Explain the underlying idea with a contrasting example. Call it a possible misunderstanding at most; "
        "it has not been confirmed by faculty.",
    ),
    "RECURRING_ERROR": Strategy(
        "Targeted pitfall",
        "The same error has come back, so let us look at that exact spot.",
        "Point at the exact recurring pitfall listed under detected rules.",
    ),
    "KNOWLEDGE_GAP": Strategy(
        "Teach from the basics",
        "Let us go back to the basics of this concept for a moment.",
        "Teach from the basics in plain words, and suggest checking the listed prerequisite concepts.",
    ),
    "DEVELOPING": Strategy(
        "Guided practice",
        "You already have part of this. Here is just enough to keep you moving.",
        "Guide the practice and give slightly less help than you think is needed.",
    ),
    "STRONG": Strategy(
        "Stretch",
        "You have handled this concept well on your own, so this is only a small pointer.",
        "Keep the hint minimal and offer a harder variation to try afterwards.",
    ),
}


@dataclass
class TutoringState:
    state: str = "INSUFFICIENT_EVIDENCE"
    mastery: float = DEFAULT_MASTERY
    findings: List[ErrorFinding] = field(default_factory=list)
    prerequisites: List[str] = field(default_factory=list)

    @property
    def strategy(self) -> Strategy:
        return STRATEGIES[self.state]

    @property
    def possible_misconceptions(self) -> List[ErrorFinding]:
        return [f for f in self.findings if f.diagnosis_state == "POSSIBLE_MISCONCEPTION"]


def read_tutoring_state(report: KnowledgeGapReport, concept_id: str) -> TutoringState:
    """
    Translate Team 2's report into one of the six states of the guide's section 8.

    The report itself uses NEEDS_ATTENTION and keeps error states separate from concept states, so the two are
    combined here. Findings that faculty dismissed, or that the learner has since fixed, are ignored.
    """
    meta = COURSE_TAXONOMY.get(concept_id)
    prerequisites = [COURSE_TAXONOMY.get(p).display_name for p in (meta.prerequisites if meta else [])]
    concept = next((c for c in report.concepts if c.concept_id == concept_id), None)
    findings = [
        e
        for e in report.errors
        if e.concept_id == concept_id and e.faculty_review != "DISMISSED" and e.reassessment_status != "IMPROVED"
    ]
    if concept is None or concept.evidence_count == 0:
        return TutoringState(prerequisites=prerequisites)

    error_states = {f.diagnosis_state for f in findings}
    if concept.evidence_count < 2:
        state = "INSUFFICIENT_EVIDENCE"
    elif "POSSIBLE_MISCONCEPTION" in error_states:
        state = "POSSIBLE_MISCONCEPTION"
    elif "RECURRING_ERROR" in error_states:
        state = "RECURRING_ERROR"
    elif concept.diagnosis_state == "STRONG":
        state = "STRONG"
    elif concept.diagnosis_state == "NEEDS_ATTENTION" or concept.estimated_mastery < GAP_BELOW:
        state = "KNOWLEDGE_GAP"
    else:
        state = "DEVELOPING"
    return TutoringState(state, concept.estimated_mastery, findings, prerequisites)


def load_tutoring_state(db: Optional[Session], student_id: int, concept_id: str) -> TutoringState:
    if db is None:
        return TutoringState()
    return read_tutoring_state(build_report(db, student_id), concept_id)


def _utc(value: Optional[datetime]) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def allowed_help_level(
    db: Optional[Session],
    student_id: int,
    activity: Optional[Activity],
    learner: TutoringState,
    reported_syntax_error: bool = False,
) -> Tuple[int, str]:
    """
    The strongest level this learner may receive on this task, with a reason that can be shown to them.
    The decision is Team 2's selector (`app.intelligence.intervention`); this function only supplies its evidence.
    """
    if db is None or activity is None:
        return 1, "No task is selected, so the tutor can only ask a guiding question."

    attempts = (
        db.query(Attempt)
        .filter(Attempt.student_id == student_id, Attempt.activity_id == activity.id)
        .order_by(Attempt.id.asc())
        .all()
    )
    last_correct = max((i for i, a in enumerate(attempts) if a.is_correct), default=-1)
    failures = attempts[last_correct + 1 :]
    if attempts and not failures:
        return 0, "You have already solved this task."

    syntax_error = reported_syntax_error
    if failures and not syntax_error:
        submission = db.query(CodeSubmission).filter(CodeSubmission.attempt_id == failures[-1].id).first()
        result = submission.execution_results[0] if submission and submission.execution_results else None
        syntax_error = bool(result and (result.compiler_output or "").strip())
    if not failures and not syntax_error:
        return 0, "Submit a first attempt on your own. Hints open up after that."

    # Help "did not work" when it was given in this run of failures and another failure followed it.
    since = _utc(attempts[last_correct].completed_at) if last_correct >= 0 else _utc(None)
    given = [
        i
        for i in db.query(Intervention)
        .filter(
            Intervention.student_id == student_id,
            Intervention.activity_id == activity.id,
            Intervention.scaffolding_tier > 0,
        )
        .all()
        if _utc(i.created_at) > since
    ]
    help_failed = any(_utc(i.created_at) < _utc(a.completed_at) for i in given for a in failures)

    decision = intervention_selector.select_intervention(
        skill_mastery={learner_concept(activity): learner.mastery},
        misconception_history={
            f.rule_code: MisconceptionRecord(
                rule_code=f.rule_code,
                name=f.name,
                concept_id=f.concept_id or "general",
                status=MisconceptionStatus.CONFIRMED,
                observation_count=f.occurrences,
                explanation=f.explanation,
                suggested_remedy=f.suggested_remedy,
            )
            for f in learner.possible_misconceptions
        },
        activity_attempt_count=len(failures),
        current_scaffolding_level=max((i.scaffolding_tier for i in given), default=0),
        independent_success_ratio=0.5,
        last_intervention_successful=False if help_failed else None,
        has_compilation_error=syntax_error,
        target_concept_id=learner_concept(activity),
    )
    level = int(decision.selected_level)
    if level == 0:
        # The first attempt has been recorded as independent; `/execution/submit` recommends tier 1 here.
        return 1, "You have made one attempt. A guiding question is available now."
    if not failures:
        return level, "Based on the syntax or validation error in your code."
    return level, f"Based on {len(failures)} attempt{'' if len(failures) == 1 else 's'} on this task so far."


def learner_concept(activity: Activity) -> str:
    return activity.topic.code if activity.topic else "general"


def assistance_for_attempt(db: Session, student_id: int, activity: Activity) -> Tuple[bool, int]:
    """
    Whether an attempt submitted now is assisted, and the strongest help level behind it (GB-02).

    Help on the task counts until the task is solved. Help on the concept (an explanation, or a hint on a sibling
    task) counts until the learner next gets something on that concept right. L0 entries give no help.
    """
    def last_correct(*criteria) -> datetime:
        row = (
            db.query(Attempt)
            .join(Activity, Attempt.activity_id == Activity.id)
            .filter(Attempt.student_id == student_id, Attempt.is_correct == True, *criteria)  # noqa: E712
            .order_by(Attempt.id.desc())
            .first()
        )
        return _utc(row.completed_at if row else None)

    on_task = last_correct(Attempt.activity_id == activity.id)
    on_topic = last_correct(Activity.topic_id == activity.topic_id)
    level = 0
    for given in (
        db.query(Intervention)
        .filter(
            Intervention.student_id == student_id,
            Intervention.scaffolding_tier > 0,
            or_(Intervention.activity_id == activity.id, Intervention.topic_id == activity.topic_id),
        )
        .all()
    ):
        at = _utc(given.created_at)
        if at > on_topic or (given.activity_id == activity.id and at > on_task):
            level = max(level, given.scaffolding_tier)
    return level > 0, level
