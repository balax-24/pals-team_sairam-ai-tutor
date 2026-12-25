"""Concept simplification (FR-03): an everyday analogy, a short example and a check question."""

from typing import Optional

from app.ai_tutor.guardrails import UnusableReply
from app.ai_tutor.ollama_client import ModelUnavailable, OllamaClient, ask_model, ollama_client
from app.ai_tutor.prompt_templates import SYSTEM_TEACHING_INSTRUCTION, build_concept_simplification_prompt
from app.ai_tutor.response_validator import ResponseValidator
from app.ai_tutor.schemas import TutorContext, TutorResponse
from app.core.logging import logger


class ConceptSimplifier:
    def __init__(self, client: Optional[OllamaClient] = None):
        self.client = client or ollama_client

    async def simplify_concept(
        self,
        context: TutorContext,
        concept_name: str,
        student_question: Optional[str] = None,
        analogy_domain: str = "everyday life",
    ) -> TutorResponse:
        try:
            text = await ask_model(
                self.client,
                build_concept_simplification_prompt(context, concept_name, student_question, analogy_domain),
                system_instruction=SYSTEM_TEACHING_INSTRUCTION,
                temperature=0.3,
                max_output_tokens=450,
            )
            return ResponseValidator.validate_and_format_simplification(text, concept_name, context=context)
        except (ModelUnavailable, UnusableReply) as exc:
            logger.warning(f"Concept fallback: {exc}")
            return ResponseValidator.get_fallback_simplification(concept_name, reason=str(exc), context=context)


concept_simplifier = ConceptSimplifier()
