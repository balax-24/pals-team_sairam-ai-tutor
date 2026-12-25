"""
Practice questions (FR-04, GB-04).

Each question handed to a learner is a stored activity, so its answer goes through `POST /attempts` like any other
and the answer key stays on the server. Questions written by the model are stored too, but they are kept out of the
course catalogue until someone reviews them (open point 3 in the guide). They are only written at all when
TUTOR_AI_PRACTICE is on; otherwise every question comes from the reviewed bank.
"""

import json
import uuid
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.ai_tutor.guardrails import UnusableReply
from app.ai_tutor.ollama_client import ModelUnavailable, OllamaClient, ask_model, ollama_client
from app.ai_tutor.prompt_templates import SYSTEM_TEACHING_INSTRUCTION, build_practice_question_prompt
from app.ai_tutor.response_validator import CHOICE_FORMATS, ResponseValidator, related_concepts
from app.ai_tutor.schemas import PracticeOption, PracticeQuestionItem, PracticeQuestionResponse, TutorContext
from app.content.assessment_items import TUTOR_PRACTICE_PREFIX
from app.core.config import settings
from app.core.logging import logger
from app.models.activity import Activity
from app.models.attempt import Attempt
from app.models.topic import Topic

_DIFFICULTY = {"beginner": "Easy", "easy": "Easy", "advanced": "Hard", "hard": "Hard"}


class PracticeGenerator:
    def __init__(self, client: Optional[OllamaClient] = None):
        self.client = client or ollama_client

    async def generate_practice_questions(
        self,
        context: TutorContext,
        target_concept: Optional[str] = None,
        difficulty: str = "Intermediate",
        count: int = 1,
        db: Optional[Session] = None,
    ) -> PracticeQuestionResponse:
        concept = target_concept or context.concept_id
        reason = None
        written: List[PracticeQuestionItem] = []
        try:
            if not settings.TUTOR_AI_PRACTICE:
                raise ModelUnavailable("Only reviewed questions are used for practice.")
            text = await ask_model(
                self.client,
                build_practice_question_prompt(context, concept, difficulty, count),
                system_instruction=SYSTEM_TEACHING_INSTRUCTION,
                temperature=0.2,
                max_output_tokens=400 * count + 300,
                response_mime_type="application/json",
            )
            written = ResponseValidator.parse_practice_questions(text, concept)[:count]
        except (ModelUnavailable, UnusableReply) as exc:
            reason = str(exc)
            logger.info(f"Practice from the question bank: {exc}")

        if db is not None:
            written = self._store(db, concept, written)
            bank = self._from_bank(db, context.student_id, concept, count - len(written))
        else:
            bank = []
        questions = written + bank
        if not questions:
            questions = ResponseValidator.get_fallback_practice_questions(concept).questions[:count]
        return PracticeQuestionResponse(
            success=True,
            is_fallback=not written,
            target_concept=concept,
            questions=questions,
            fallback_reason=None if written else reason,
        )

    @staticmethod
    def _store(db: Session, concept: str, questions: List[PracticeQuestionItem]) -> List[PracticeQuestionItem]:
        """Save generated questions as activities and strip the key from what the learner receives."""
        topic = db.query(Topic).filter(Topic.code == concept).first()
        if topic is None or not questions:
            return questions
        stored: List[Tuple[Activity, PracticeQuestionItem]] = []
        for q in questions:
            prompt = f"{q.prompt}\n\n```\n{q.sample_code_snippet}\n```" if q.sample_code_snippet else q.prompt
            activity = Activity(
                topic_id=topic.id,
                title=f"Practice: {topic.name}"[:150],
                slug=f"{TUTOR_PRACTICE_PREFIX}{uuid.uuid4().hex}",
                activity_type="mcq",
                difficulty=_DIFFICULTY.get(q.difficulty.lower(), "Medium"),
                description_md=prompt,
                starter_template="",
                test_cases_json=json.dumps(
                    {
                        "format": "mcq",
                        "multi": False,
                        "options": [o.model_dump() for o in q.options],
                        "correct": [q.correct_option_id],
                        "accepted": [],
                        "explanation": q.explanation,
                    }
                ),
                is_active=True,
            )
            db.add(activity)
            stored.append((activity, q))
        db.commit()
        return [_as_item(activity, concept, "tutor_model") for activity, _ in stored]

    @staticmethod
    def _from_bank(db: Session, student_id: int, concept: str, count: int) -> List[PracticeQuestionItem]:
        """Reviewed questions on the concept, new ones first. Related concepts fill in when it has none."""
        if count <= 0:
            return []
        attempts = db.query(Attempt.activity_id, Attempt.is_correct).filter(Attempt.student_id == student_id).all()
        solved = {a for a, correct in attempts if correct}
        tried = {a for a, _ in attempts}
        for code in related_concepts(concept):
            rows = (
                db.query(Activity)
                .join(Topic, Activity.topic_id == Topic.id)
                .filter(
                    Topic.code == code,
                    Activity.is_active == True,  # noqa: E712
                    Activity.activity_type.in_(CHOICE_FORMATS),
                    Activity.slug.notlike(f"{TUTOR_PRACTICE_PREFIX}%"),
                )
                .all()
            )
            if rows:
                rows.sort(key=lambda a: (a.id in solved, a.id in tried, a.id))
                return [_as_item(a, code, "question_bank") for a in rows[:count]]
        return []


def _as_item(activity: Activity, concept: str, source: str) -> PracticeQuestionItem:
    spec = json.loads(activity.test_cases_json)
    return PracticeQuestionItem(
        question_id=activity.slug,
        activity_id=activity.id,
        title=activity.title,
        prompt=activity.description_md,
        options=[PracticeOption(**o) for o in spec["options"]],
        target_skill=concept,
        difficulty=activity.difficulty,
        format=activity.activity_type,
        multi=bool(spec.get("multi")),
        source=source,
    )


practice_generator = PracticeGenerator()
