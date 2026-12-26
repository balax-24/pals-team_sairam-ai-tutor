"""
Context Retrieval Interface for Web and Mobile Application Development AI Tutoring.
Aggregates curricular location, learner cognitive state, code, and validation/execution evidence.
"""

from typing import Optional
from sqlalchemy.orm import Session

from app.ai_tutor.concepts import ConceptRef, rule_engine
from app.ai_tutor.learner_profile import LearnerProfile
from app.ai_tutor.learner_policy import TutoringState, load_tutoring_state
from app.ai_tutor.learner_state_bridge import LearnerStateBridge, learner_state_bridge
from app.ai_tutor.schemas import CodeExecutionEvidence, TutorContext
from app.core.logging import logger
from app.models.activity import Activity
from app.models.attempt import Attempt
from app.models.topic import Topic


class ContextRetriever:
    """
    Assembles a coherent TutorContext for the AI Tutor from DB entities,
    cognitive models, and incoming runtime/validator parameters.
    """

    def __init__(self, state_bridge: Optional[LearnerStateBridge] = None):
        self.state_bridge = state_bridge or learner_state_bridge

    def build_context(
        self,
        student_id: int,
        db: Optional[Session] = None,
        topic_id: Optional[int] = None,
        activity_id: Optional[int] = None,
        scaffold_level: Optional[int] = None,
        current_code: str = "",
        execution_evidence: Optional[CodeExecutionEvidence] = None,
        concept: Optional[ConceptRef] = None,
        learner: Optional[TutoringState] = None,
        profile: Optional[LearnerProfile] = None,
    ) -> TutorContext:
        """Retrieves all necessary context variables for intelligent Web & Mobile tutoring."""
        subject_name = "Web and Mobile Application Development"
        unit_name = "Module 1: Web Foundations and HTML5"
        topic_name = "HTML Forms"
        subtopic_name = "Accessible Forms, Labels, and Validation"

        if concept is not None:
            topic_id = concept.topic_id or topic_id
            topic_name = concept.name
            learner = learner or load_tutoring_state(db, student_id, concept.concept_id)
        learner = learner or TutoringState()

        if db is not None:
            try:
                if activity_id:
                    activity = db.query(Activity).filter(Activity.id == activity_id).first()
                    if activity and activity.topic:
                        topic_id = activity.topic_id
                        subtopic_name = activity.title

                if topic_id:
                    topic = db.query(Topic).filter(Topic.id == topic_id).first()
                    if topic:
                        topic_name = topic.name
                        if topic.unit:
                            unit_name = topic.unit.title
                            if topic.unit.subject:
                                subject_name = topic.unit.subject.name
            except Exception as exc:
                logger.warning(f"ContextRetriever metadata lookup failed: {exc}")

        skills = self.state_bridge.get_learner_cognitive_profile(
            db=db,
            student_id=student_id,
            topic_id=topic_id,
        )

        effective_scaffold = scaffold_level if scaffold_level is not None else 1
        evidence = execution_evidence or CodeExecutionEvidence(has_evidence=False)

        # Team 2's report is the authority on what recurs; it also respects findings that faculty dismissed.
        if db is not None and concept is not None:
            skills["confirmed_misconceptions"] = [f.name for f in learner.possible_misconceptions]
            skills["recent_errors"] = [f"{f.rule_code}: {f.name}" for f in learner.findings]
        detected = rule_engine.diagnose(code=current_code, runtime_error=evidence.stderr or "")
        if concept is not None:
            detected.sort(key=lambda rule: rule["concept_id"] != concept.concept_id)  # most relevant rule first
        activity = concept.activity if concept else None
        open_tasks = []
        if db is not None and concept is not None and activity is None and concept.topic_id is not None:
            solved = {
                a for (a,) in db.query(Attempt.activity_id).filter(Attempt.student_id == student_id, Attempt.is_correct == True)  # noqa: E712
            }
            open_tasks = [
                (a.solution_reference, a.starter_template or "")
                for a in db.query(Activity).filter(Activity.topic_id == concept.topic_id, Activity.solution_reference.isnot(None))
                if a.id not in solved
            ]

        return TutorContext(
            student_id=student_id,
            subject=subject_name,
            unit=unit_name,
            topic=topic_name,
            subtopic=subtopic_name,
            estimated_mastery=skills["estimated_mastery"],
            mastery_level_label=skills["mastery_level_label"],
            previous_errors=skills["recent_errors"],
            previous_assistance=skills["recent_interventions"],
            scaffold_level=effective_scaffold,
            current_code=current_code,
            execution_evidence=evidence,
            confirmed_misconceptions=skills["confirmed_misconceptions"],
            candidate_misconceptions=skills["candidate_misconceptions"],
            concept_id=concept.concept_id if concept else "html_forms",
            detected_rules=detected,
            learner=learner,
            profile_notes=profile.prompt_notes(concept.concept_id) if profile and concept else [],
            starter_code=(activity.starter_template or "") if activity else "",
            open_tasks=open_tasks,
            reference_solution=(activity.solution_reference or "") if activity else "",
        )


context_retriever = ContextRetriever()
