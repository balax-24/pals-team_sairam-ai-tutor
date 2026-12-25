"""
Error explanations (FR-02).
Every explanation opens with the error text and rule codes that Team 2's checks produced, so it is always
grounded in evidence, whether the wording comes from the model or from the templates.
"""

from typing import Any, Dict, Optional

from app.ai_tutor.guardrails import UnusableReply
from app.ai_tutor.ollama_client import ModelUnavailable, OllamaClient, ask_model, ollama_client
from app.ai_tutor.prompt_templates import SYSTEM_TEACHING_INSTRUCTION, build_error_explanation_prompt
from app.ai_tutor.response_validator import ResponseValidator
from app.ai_tutor.schemas import TutorContext, TutorResponse
from app.core.logging import logger


class ErrorExplainer:
    def __init__(self, client: Optional[OllamaClient] = None):
        self.client = client or ollama_client

    async def explain_error(
        self,
        context: TutorContext,
        compiler_error: Optional[str] = None,
        runtime_error: Optional[str] = None,
        failed_test_details: Optional[Dict[str, Any]] = None,
    ) -> TutorResponse:
        evidence = ResponseValidator.describe_evidence(compiler_error, runtime_error, failed_test_details)
        if not evidence:
            return TutorResponse(
                success=True,
                is_fallback=True,
                content="No execution error evidence was provided, so there is nothing to explain yet.",
                actionable_next_step="Run the checks first, then ask about the error they report.",
                scaffold_level=0,
                pedagogical_strategy="Evidence required",
                fallback_reason="No error evidence supplied",
            )
        try:
            text = await ask_model(
                self.client,
                build_error_explanation_prompt(context, compiler_error, runtime_error, failed_test_details),
                system_instruction=SYSTEM_TEACHING_INSTRUCTION,
                temperature=0.2,
                max_output_tokens=400,
            )
            return ResponseValidator.validate_and_format_error_explanation(text, evidence=evidence, context=context)
        except (ModelUnavailable, UnusableReply) as exc:
            logger.warning(f"Error explanation fallback: {exc}")
            return ResponseValidator.get_fallback_error_explanation(evidence=evidence, reason=str(exc), context=context)


error_explainer = ErrorExplainer()
