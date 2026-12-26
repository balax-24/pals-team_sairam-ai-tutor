"""
Tutor orchestration: resolve the concept, read Team 2's diagnosis, cap the help level, produce the reply, log it.

The tutor reads mastery and never writes it, and it never grades. Help is only returned once it is in the
intervention log, because an unlogged hint would make the next attempt look independent.
"""

import uuid
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.ai_tutor.chat import ChatResponder, Turn, load_turns
from app.ai_tutor.concept_simplifier import ConceptSimplifier
from app.ai_tutor.concepts import ConceptRef, concept_of_message, resolve_concept
from app.ai_tutor.context_retriever import ContextRetriever, context_retriever
from app.ai_tutor.error_explainer import ErrorExplainer
from app.ai_tutor.hint_generator import HintGenerator
from app.ai_tutor.learner_policy import allowed_help_level, load_tutoring_state
from app.ai_tutor.learner_profile import LearnerProfile, load_profile
from app.ai_tutor.ollama_client import OllamaClient, ollama_client
from app.ai_tutor.practice_generator import PracticeGenerator
from app.ai_tutor.schemas import (
    ChatConversation,
    ChatRequest,
    ChatTurn,
    CodeExecutionEvidence,
    ConceptSimplificationRequest,
    ErrorExplanationRequest,
    HintRequest,
    PracticeQuestionRequest,
    PracticeQuestionResponse,
    TutorContext,
    TutorResponse,
)
from app.content.assessment_items import QUESTION_FORMATS
from app.core.logging import logger
from app.models.interaction_event import InteractionEvent
from app.models.intervention import Intervention
from app.services.report_service import build_report
from app.utilities.exceptions import AppException
from ml_models.course_topics import COURSE_TAXONOMY, MVP_CONCEPT_IDS

MAX_CONCEPTS_PER_SET = 3


class TutorOrchestrator:
    def __init__(
        self,
        retriever: Optional[ContextRetriever] = None,
        client: Optional[OllamaClient] = None,
        hints: Optional[HintGenerator] = None,
        explainer: Optional[ErrorExplainer] = None,
        simplifier: Optional[ConceptSimplifier] = None,
        practice: Optional[PracticeGenerator] = None,
        chat: Optional[ChatResponder] = None,
    ):
        self.retriever = retriever or context_retriever
        self.client = client or ollama_client
        self.hints = hints or HintGenerator(client=self.client)
        self.explainer = explainer or ErrorExplainer(client=self.client)
        self.simplifier = simplifier or ConceptSimplifier(client=self.client)
        self.practice = practice or PracticeGenerator(client=self.client)
        self.chat = chat or ChatResponder(client=self.client)

    async def get_health_status(self) -> Dict[str, Any]:
        return {
            "orchestrator_status": "ready",
            "llm": await self.client.check_health(),
            "teaching_invariants_enforced": True,
            "fallback_engine_available": True,
        }

    # ------------------------------------------------------------ FR-01

    async def provide_scaffolded_hint(self, request: HintRequest, db: Optional[Session] = None) -> TutorResponse:
        error_text = "\n".join(filter(None, (request.compiler_error, request.runtime_error)))
        concept = self._concept(
            db, topic_id=request.topic_id, activity_id=request.activity_id, code=request.current_code, error_text=error_text
        )
        if concept.activity is not None and concept.activity.activity_type in QUESTION_FORMATS:
            raise AppException("Hints are for coding tasks. For a question, ask the tutor to explain the concept.", status_code=400)

        learner = load_tutoring_state(db, request.student_id, concept.concept_id)
        allowed, why = allowed_help_level(
            db, request.student_id, concept.activity, learner, reported_syntax_error=bool((request.compiler_error or "").strip())
        )
        level = allowed if request.scaffold_level is None else min(request.scaffold_level, allowed)
        metadata = {"requested_level": request.scaffold_level, "allowed_level": allowed, "level_reason": why}

        if level == 0:
            return TutorResponse(
                success=True,
                is_fallback=True,
                content=why if allowed == 0 else "Level 0 is your independent attempt, so no help is shown.",
                actionable_next_step="Try it on your own first.",
                scaffold_level=0,
                pedagogical_strategy="L0: Independent attempt",
                fallback_reason="No help is generated at L0",
                metadata={**metadata, "concept_id": concept.concept_id, "logged": False},
            )

        context = self.retriever.build_context(
            student_id=request.student_id,
            db=db,
            activity_id=request.activity_id,
            scaffold_level=level,
            current_code=request.current_code,
            execution_evidence=CodeExecutionEvidence(
                has_evidence=bool(error_text or request.execution_status or request.failing_input),
                status=request.execution_status,
                stderr=error_text or None,
                failed_test_case={"input": request.failing_input} if request.failing_input else None,
            ),
            concept=concept,
            learner=learner,
            profile=await load_profile(db, request.student_id),
        )
        response = await self.hints.generate_hint(context)
        return self._finish(db, request.student_id, concept, context, response, "hint", metadata)

    # ------------------------------------------------------------ FR-02

    async def explain_code_error(self, request: ErrorExplanationRequest, db: Optional[Session] = None) -> TutorResponse:
        error_text = "\n".join(filter(None, (request.compiler_error, request.runtime_error)))
        concept = self._concept(
            db, topic_id=request.topic_id, activity_id=request.activity_id, code=request.code, error_text=error_text
        )
        status = "Validation Error" if request.compiler_error else "Runtime Error" if request.runtime_error else "Wrong Answer"
        context = self.retriever.build_context(
            student_id=request.student_id,
            db=db,
            activity_id=request.activity_id,
            scaffold_level=2,
            current_code=request.code,
            execution_evidence=CodeExecutionEvidence(
                has_evidence=bool(error_text or request.failing_test_details),
                status=status,
                stderr=error_text or None,
                failed_test_case=request.failing_test_details,
            ),
            concept=concept,
            profile=await load_profile(db, request.student_id),
        )
        response = await self.explainer.explain_error(
            context=context,
            compiler_error=request.compiler_error,
            runtime_error=request.runtime_error,
            failed_test_details=request.failing_test_details,
        )
        return self._finish(db, request.student_id, concept, context, response, "error_explanation")

    # ------------------------------------------------------------ FR-03

    async def simplify_concept(self, request: ConceptSimplificationRequest, db: Optional[Session] = None) -> TutorResponse:
        concept = self._concept(db, concept_text=request.concept_name)
        context = self.retriever.build_context(
            student_id=request.student_id, db=db, scaffold_level=1, concept=concept, profile=await load_profile(db, request.student_id)
        )
        known = COURSE_TAXONOMY.is_valid(request.concept_name.strip())
        response = await self.simplifier.simplify_concept(
            context=context,
            concept_name=concept.name if known else request.concept_name,
            student_question=request.student_question,
            analogy_domain=(request.target_analogy_domain or "everyday life").replace("_", " "),
        )
        return self._finish(db, request.student_id, concept, context, response, "concept_explanation")

    async def simplify_dsa_concept(self, request: ConceptSimplificationRequest, db: Optional[Session] = None) -> TutorResponse:
        """Compatibility alias for `simplify_concept`."""
        return await self.simplify_concept(request=request, db=db)

    # ------------------------------------------------------------ FR-04

    async def generate_targeted_practice(
        self, request: PracticeQuestionRequest, db: Optional[Session] = None
    ) -> PracticeQuestionResponse:
        concepts, reason = self._practice_targets(request, db, await load_profile(db, request.student_id))
        concepts = concepts[: min(request.count, MAX_CONCEPTS_PER_SET)]
        share, extra = divmod(request.count, len(concepts))
        sets: List[PracticeQuestionResponse] = []
        for i, concept in enumerate(concepts):
            context = self.retriever.build_context(student_id=request.student_id, db=db, concept=concept)
            practice = await self.practice.generate_practice_questions(
                context=context,
                target_concept=concept.concept_id,
                difficulty=request.difficulty or "Intermediate",
                count=share + (1 if i < extra else 0),
                db=db,
            )
            sets.append(practice)
            # A question on its own gives no help, so it is logged at L0 and its answer stays independent.
            self._log(
                db,
                request.student_id,
                concept,
                level=0,
                kind="practice_set",
                strategy=context.learner.strategy.name,
                content="\n".join(f"[activity {q.activity_id}] {q.title}" for q in practice.questions),
                is_llm_generated=not practice.is_fallback,
            )
        return PracticeQuestionResponse(
            success=True,
            is_fallback=all(s.is_fallback for s in sets),
            target_concept=concepts[0].concept_id,
            target_concepts=[c.concept_id for c in concepts],
            selection_reason=reason,
            questions=[q for s in sets for q in s.questions],
            fallback_reason=next((s.fallback_reason for s in sets if s.fallback_reason), None),
        )

    def _practice_targets(
        self, request: PracticeQuestionRequest, db: Optional[Session], profile: LearnerProfile
    ) -> Tuple[List[ConceptRef], str]:
        if request.target_concept or request.topic_id:
            chosen = self._concept(db, topic_id=request.topic_id, concept_text=request.target_concept or "")
            return [chosen], "You chose this concept."
        report = build_report(db, request.student_id) if db is not None else None
        if report and report.next_priorities:
            codes, reason = [p.topic_code for p in report.next_priorities], "From the next priorities in your report."
        else:
            weakest = sorted(
                (c for c in (report.concepts if report else []) if c.evidence_count and c.diagnosis_state != "STRONG"),
                key=lambda c: c.estimated_mastery,
            )
            if weakest:
                codes, reason = [c.concept_id for c in weakest], "From the concepts you are still building."
            elif profile.practice_concepts():
                codes, reason = profile.practice_concepts(), "From the weak areas in your learner profile."
            else:
                codes, reason = [MVP_CONCEPT_IDS[0]], "A starting point, since there are no attempts yet."
        return [resolve_concept(db, concept_text=code) for code in codes], reason

    # ------------------------------------------------------------ chat

    async def answer_chat(self, request: ChatRequest, db: Optional[Session] = None) -> TutorResponse:
        message = request.message.strip()
        if not message:
            raise AppException("Write a message first.", status_code=422)
        turns = load_turns(db, request.student_id)
        conversation = [t for t in turns if request.conversation_id and t.conversation_id == request.conversation_id]
        conversation_id = conversation[-1].conversation_id if conversation else uuid.uuid4().hex
        last_concept = next((t.concept_id for t in reversed(conversation) if t.concept_id), None)

        if request.activity_id is not None:
            concept = self._concept(db, activity_id=request.activity_id)
            if concept.activity is not None and concept.activity.activity_type in QUESTION_FORMATS:
                raise AppException("Chat can help with coding tasks and concepts, not with quiz questions.", status_code=400)
        elif request.concept:
            concept = self._concept(db, concept_text=request.concept)
        else:
            concept = resolve_concept(db, concept_text=concept_of_message(message, last_concept) or "-")

        def give(response: TutorResponse, **about: Any) -> TutorResponse:
            response.metadata = {**response.metadata, "conversation_id": conversation_id, **about}
            return response

        def turn(response: TutorResponse) -> Turn:
            return Turn(
                conversation_id, concept.concept_id if concept else None, request.activity_id, message,
                response.content, response.scaffold_level, response.is_fallback,
            )

        def without_help(text: str, step: str) -> TutorResponse:
            response = TutorResponse(
                success=True, is_fallback=True, content=text, actionable_next_step=step, scaffold_level=0,
                pedagogical_strategy="L0: No help given", fallback_reason="No help is generated at L0",
            )
            if db is not None:
                self._save(db, turn(response).as_event(request.student_id, concept.topic_id if concept else None))
            return give(response, concept_id=concept.concept_id if concept else None, logged=False)

        if concept is None:
            return without_help(
                "I can help with this course: HTML, CSS, JavaScript, APIs, databases, security and mobile web. Which part is your question about?",
                "Name the concept, or pick it from the list.",
            )

        learner = load_tutoring_state(db, request.student_id, concept.concept_id)
        level, why = 1, ""
        if concept.activity is not None:
            level, why = allowed_help_level(db, request.student_id, concept.activity, learner)
            if level == 0:
                return without_help(f"{why} You can still ask about the concept on the Tutor page.", "Try it on your own first.")

        context = self.retriever.build_context(
            student_id=request.student_id, db=db, activity_id=request.activity_id, scaffold_level=level,
            current_code=request.current_code, concept=concept, learner=learner,
            profile=await load_profile(db, request.student_id),
        )
        response = await self.chat.reply(
            context,
            message,
            conversation,
            task=concept.activity.description_md if concept.activity else "",
            earlier_replies=self._help_given(db, request.student_id, concept),
        )
        kind = "chat_follow_up" if conversation else "chat"
        response = self._finish(
            db, request.student_id, concept, context, response, kind, {"level_reason": why},
            also=turn(response).as_event(request.student_id, concept.topic_id),
        )
        return give(response, concept_name=concept.name)

    @staticmethod
    def _help_given(db: Optional[Session], student_id: int, concept: ConceptRef) -> str:
        """Everything the tutor has already said about this task: hints, error explanations and chat."""
        if db is None or concept.activity is None:
            return ""
        rows = db.query(Intervention.hint_content).filter(
            Intervention.student_id == student_id, Intervention.activity_id == concept.activity.id
        )
        return "\n".join(text for (text,) in rows)

    @staticmethod
    def latest_conversation(db: Session, student_id: int, activity_id: Optional[int] = None) -> ChatConversation:
        turns = [t for t in load_turns(db, student_id) if t.activity_id == activity_id]
        if not turns:
            return ChatConversation()
        turns = [t for t in turns if t.conversation_id == turns[-1].conversation_id]
        return ChatConversation(
            conversation_id=turns[-1].conversation_id,
            concept_id=turns[-1].concept_id,
            turns=[ChatTurn(message=t.message, reply=t.reply, scaffold_level=t.level, is_fallback=t.is_fallback, at=t.at) for t in turns],
        )

    # ------------------------------------------------------------ shared

    @staticmethod
    def _concept(db: Optional[Session], **request: Any) -> ConceptRef:
        concept = resolve_concept(db, **request)
        if concept is None:
            raise AppException(
                "The tutor could not match this to a course concept. Choose a task or a topic and ask again.", status_code=422
            )
        return concept

    def _finish(
        self,
        db: Optional[Session],
        student_id: int,
        concept: ConceptRef,
        context: TutorContext,
        response: TutorResponse,
        kind: str,
        extra: Optional[Dict[str, Any]] = None,
        also: Optional[InteractionEvent] = None,
    ) -> TutorResponse:
        logged = False
        if response.scaffold_level > 0:
            logged = self._log(
                db, student_id, concept, response.scaffold_level, kind, context.learner.strategy.name,
                response.content, not response.is_fallback, also,
            )
        response.metadata = {
            "concept_id": concept.concept_id,
            "diagnosis_state": context.learner.state,
            "rule_codes": [r["rule_code"] for r in context.detected_rules],
            "logged": logged,
            "profile_used": bool(context.profile_notes),
            **(extra or {}),
        }
        return response

    @classmethod
    def _log(
        cls,
        db: Optional[Session],
        student_id: int,
        concept: ConceptRef,
        level: int,
        kind: str,
        strategy: str,
        content: str,
        is_llm_generated: bool,
        also: Optional[InteractionEvent] = None,
    ) -> bool:
        """GB-01: record the help. `also` is saved in the same transaction."""
        if db is None:
            return False
        if concept.topic_id is None:
            logger.warning(f"Tutor help not logged: concept '{concept.concept_id}' has no topic row. Is the course seeded?")
            return False
        intervention = Intervention(
            student_id=student_id,
            topic_id=concept.topic_id,
            activity_id=concept.activity.id if concept.activity else None,
            intervention_type=kind,
            scaffolding_tier=level,
            trigger_reason=f"{concept.concept_id}: {strategy}"[:100],
            hint_content=content,
            is_llm_generated=is_llm_generated,
        )
        cls._save(db, *filter(None, (intervention, also)))
        return True

    @staticmethod
    def _save(db: Session, *rows: Any) -> None:
        """A write failure withholds the help instead of giving it unrecorded."""
        try:
            db.add_all(rows)
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.error(f"Could not write the intervention log: {exc}")
            raise AppException("The tutor could not record this help, so it was not shown. Please try again.", status_code=503)


tutor_orchestrator = TutorOrchestrator()
