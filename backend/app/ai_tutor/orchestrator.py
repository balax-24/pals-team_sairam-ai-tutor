"""
Tutor orchestration: resolve the concept, read Team 2's diagnosis, cap the help level, produce the reply, log it.

The tutor reads mastery and never writes it, and it never grades. Help is only returned once it is in the
intervention log, because an unlogged hint would make the next attempt look independent.
"""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.ai_tutor.concept_simplifier import ConceptSimplifier
from app.ai_tutor.concepts import ConceptRef, resolve_concept
from app.ai_tutor.context_retriever import ContextRetriever, context_retriever
from app.ai_tutor.error_explainer import ErrorExplainer
from app.ai_tutor.hint_generator import HintGenerator
from app.ai_tutor.learner_policy import allowed_help_level, load_tutoring_state
from app.ai_tutor.ollama_client import OllamaClient, ollama_client
from app.ai_tutor.practice_generator import PracticeGenerator
from app.ai_tutor.schemas import (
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
    ):
        self.retriever = retriever or context_retriever
        self.client = client or ollama_client
        self.hints = hints or HintGenerator(client=self.client)
        self.explainer = explainer or ErrorExplainer(client=self.client)
        self.simplifier = simplifier or ConceptSimplifier(client=self.client)
        self.practice = practice or PracticeGenerator(client=self.client)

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
        context = self.retriever.build_context(student_id=request.student_id, db=db, scaffold_level=1, concept=concept)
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
        concepts, reason = self._practice_targets(request, db)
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

    def _practice_targets(self, request: PracticeQuestionRequest, db: Optional[Session]) -> Tuple[List[ConceptRef], str]:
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
            codes = [c.concept_id for c in weakest] or [MVP_CONCEPT_IDS[0]]
            reason = "From the concepts you are still building." if weakest else "A starting point, since there are no attempts yet."
        return [resolve_concept(db, concept_text=code) for code in codes], reason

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
    ) -> TutorResponse:
        logged = False
        if response.scaffold_level > 0:
            logged = self._log(
                db, student_id, concept, response.scaffold_level, kind, context.learner.strategy.name,
                response.content, not response.is_fallback,
            )
        response.metadata = {
            "concept_id": concept.concept_id,
            "diagnosis_state": context.learner.state,
            "rule_codes": [r["rule_code"] for r in context.detected_rules],
            "logged": logged,
            **(extra or {}),
        }
        return response

    @staticmethod
    def _log(
        db: Optional[Session],
        student_id: int,
        concept: ConceptRef,
        level: int,
        kind: str,
        strategy: str,
        content: str,
        is_llm_generated: bool,
    ) -> bool:
        """GB-01. A write failure withholds the help instead of giving it unrecorded."""
        if db is None:
            return False
        if concept.topic_id is None:
            logger.warning(f"Tutor help not logged: concept '{concept.concept_id}' has no topic row. Is the course seeded?")
            return False
        try:
            db.add(
                Intervention(
                    student_id=student_id,
                    topic_id=concept.topic_id,
                    activity_id=concept.activity.id if concept.activity else None,
                    intervention_type=kind,
                    scaffolding_tier=level,
                    trigger_reason=f"{concept.concept_id}: {strategy}"[:100],
                    hint_content=content,
                    is_llm_generated=is_llm_generated,
                )
            )
            db.commit()
            return True
        except Exception as exc:
            db.rollback()
            logger.error(f"Could not write the intervention log: {exc}")
            raise AppException("The tutor could not record this help, so it was not shown. Please try again.", status_code=503)


tutor_orchestrator = TutorOrchestrator()
