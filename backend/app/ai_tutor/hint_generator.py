"""
Hint generation (FR-01, FR-05, FR-06).
The level has already been capped by `learner_policy`; this module only words the help for that level.
"""

from typing import Optional

from app.ai_tutor.guardrails import UnusableReply
from app.ai_tutor.ollama_client import ModelUnavailable, OllamaClient, ask_model, ollama_client
from app.ai_tutor.prompt_templates import SYSTEM_TEACHING_INSTRUCTION, build_hint_prompt
from app.ai_tutor.response_validator import ResponseValidator
from app.ai_tutor.schemas import TutorContext, TutorResponse
from app.core.logging import logger


class HintGenerator:
    def __init__(self, client: Optional[OllamaClient] = None):
        self.client = client or ollama_client

    async def generate_hint(self, context: TutorContext) -> TutorResponse:
        level = context.scaffold_level
        prompt = build_hint_prompt(context)
        if level == 5 and context.reference_solution:
            prompt += f"\n\nREFERENCE SOLUTION TO ANNOTATE:\n```\n{context.reference_solution}\n```"
        try:
            text = await ask_model(
                self.client,
                prompt,
                system_instruction=SYSTEM_TEACHING_INSTRUCTION,
                temperature=0.3,
                max_output_tokens=700 if level >= 4 else 350,
            )
            return ResponseValidator.validate_and_format_hint(
                llm_text=text,
                scaffold_level=level,
                pedagogical_strategy=f"L{level}: {context.learner.strategy.name}",
                context=context,
            )
        except (ModelUnavailable, UnusableReply) as exc:
            logger.warning(f"Hint fallback: {exc}")
            return ResponseValidator.get_fallback_hint(scaffold_level=level, reason=str(exc), context=context)


hint_generator = HintGenerator()
