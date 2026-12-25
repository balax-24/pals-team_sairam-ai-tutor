"""
Turns model text, or a built-in template, into a validated tutor response.
All rule checks live in `guardrails`; this module applies them and adds the closing next step.
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.ai_tutor import templates
from app.ai_tutor.concepts import rule_engine
from app.ai_tutor.guardrails import UnusableReply, check_grounding, remove_claims, withhold_solution
from app.ai_tutor.schemas import (
    PracticeOption,
    PracticeQuestionItem,
    PracticeQuestionResponse,
    TutorContext,
    TutorResponse,
)
from app.content.assessment_items import ASSESSMENT_ITEMS
from app.core.logging import logger
from app.intelligence.scaffolding import WEB_MOBILE_SCAFFOLDS, ScaffoldingLevel
from ml_models.course_topics import COURSE_TAXONOMY

CHOICE_FORMATS = ("mcq", "multi_select", "debugging", "scenario")
# Accepts "Next step: ..." and a "### Next Step" heading followed by one paragraph.
_NEXT_STEP_LINE = re.compile(
    r"\n+[#*\s]*(?:next steps?|recommended action)[*\s]*(?::|-|\n)[*\s]*(?P<step>[^\n]+)\s*\Z", re.IGNORECASE
)


def _end_with_step(text: str, default_step: str) -> Tuple[str, str]:
    """Every reply ends with exactly one next step, and the same step is returned as a field."""
    match = _NEXT_STEP_LINE.search(text)
    step = match["step"].strip(" *_") if match else default_step
    body = text[: match.start()] if match else text
    return f"{body.rstrip()}\n\nNext step: {step}", step


def _codes(context: Optional[TutorContext]) -> List[str]:
    if context is None:
        return []
    return list(dict.fromkeys([r["rule_code"] for r in context.detected_rules] + [f.rule_code for f in context.learner.findings]))


def gives_answer_away(options: List[PracticeOption], key: str, question: str) -> bool:
    """True when the words that set the right option apart are already in the question, and no wrong option's are."""
    def words(text: str) -> set:
        return set(re.findall(r"[\w-]+", text.lower()))

    shared = set.intersection(*(words(o.text) for o in options))
    asked = words(question)
    shown = {o.id: bool(words(o.text) - shared) and words(o.text) - shared <= asked for o in options}
    return shown[key] and sum(shown.values()) == 1


class ResponseValidator:
    # ------------------------------------------------------------ hints

    @classmethod
    def validate_and_format_hint(
        cls, llm_text: str, scaffold_level: int, pedagogical_strategy: str, context: Optional[TutorContext] = None
    ) -> TutorResponse:
        text = withhold_solution(
            llm_text.strip(),
            scaffold_level,
            solution=context.reference_solution if context else "",
            student_code=f"{context.starter_code}\n{context.current_code}" if context else "",
        )
        text = remove_claims(text)
        check_grounding(text, _codes(context))
        text, step = _end_with_step(text, templates.next_step(scaffold_level, context.learner.state if context else ""))
        return TutorResponse(
            success=True,
            is_fallback=False,
            content=text,
            actionable_next_step=step,
            scaffold_level=scaffold_level,
            pedagogical_strategy=pedagogical_strategy,
        )

    @classmethod
    def get_fallback_hint(
        cls, scaffold_level: int, reason: str = "Ollama unavailable", context: Optional[TutorContext] = None
    ) -> TutorResponse:
        level = min(max(scaffold_level, 0), 5)
        if context is None:
            scaffold = WEB_MOBILE_SCAFFOLDS[ScaffoldingLevel(level)]
            text, strategy, state = scaffold["prompt"], scaffold["intent"], ""
        else:
            state = context.learner.state
            strategy = f"L{level}: {context.learner.strategy.name}"
            text = templates.hint(
                context.concept_id, level, context.learner, context.detected_rules, context.starter_code, context.reference_solution
            )
        text, step = _end_with_step(text, templates.next_step(level, state))
        return TutorResponse(
            success=True,
            is_fallback=True,
            content=text,
            actionable_next_step=step,
            scaffold_level=level,
            pedagogical_strategy=strategy,
            fallback_reason=reason,
        )

    # ------------------------------------------------------------ error explanations

    @staticmethod
    def describe_evidence(
        compiler_error: Optional[str] = None,
        runtime_error: Optional[str] = None,
        failed_test: Optional[Dict[str, Any]] = None,
    ) -> str:
        parts = [e.strip() for e in (compiler_error, runtime_error) if e and e.strip()]
        if failed_test and failed_test.get("check"):
            result = str(failed_test.get("result") or "").strip()
            parts.append(f"Failed check: {failed_test['check']}" + (f" Result: {result}." if result else ""))
        elif failed_test:
            parts.append("Failed check: " + ", ".join(f"{k} = {v}" for k, v in failed_test.items()))
        return "\n".join(parts)[:800]

    @staticmethod
    def _evidence_header(evidence: str, rules: List[Dict[str, Any]]) -> str:
        cited = "; ".join(f"{r['rule_code']} ({r['name']})" for r in rules[:3])
        return f"What the checks reported: {evidence}" + (f"\nMatching rule: {cited}" if cited else "")

    @classmethod
    def validate_and_format_error_explanation(
        cls, llm_text: str, evidence: str = "", context: Optional[TutorContext] = None
    ) -> TutorResponse:
        text = withhold_solution(
            llm_text.strip(),
            2,
            solution=context.reference_solution if context else "",
            student_code=f"{context.starter_code}\n{context.current_code}" if context else "",
        )
        text = remove_claims(text)
        check_grounding(text, _codes(context))
        if evidence:
            text = f"{cls._evidence_header(evidence, context.detected_rules if context else [])}\n\n{text}"
        text, step = _end_with_step(text, "Go to the line or element named above, change that one thing, and run the checks again.")
        return TutorResponse(
            success=True, is_fallback=False, content=text, actionable_next_step=step, scaffold_level=2,
            pedagogical_strategy="Error explanation",
        )

    @classmethod
    def get_fallback_error_explanation(
        cls,
        compiler_error: Optional[str] = None,
        runtime_error: Optional[str] = None,
        reason: str = "Ollama unavailable",
        evidence: str = "",
        context: Optional[TutorContext] = None,
    ) -> TutorResponse:
        evidence = evidence or cls.describe_evidence(compiler_error, runtime_error) or "No error text was supplied."
        rules = context.detected_rules if context else rule_engine.diagnose(code="", runtime_error=evidence)
        rule = templates.rule_for(context.concept_id if context else "", rules)
        if rule:
            body = f"{rule['explanation']}\n\nWhat to look at: {rule['suggested_remedy']}"
        else:
            body = (
                "Read the message from left to right: it usually names what went wrong first, then where. "
                "Find that element, property or line in your code and compare it with what the task asks for."
            )
        text, step = _end_with_step(
            f"{cls._evidence_header(evidence, rules)}\n\n{body}",
            "Find the part of your code this points to, change that one thing, and run the checks again.",
        )
        return TutorResponse(
            success=True, is_fallback=True, content=text, actionable_next_step=step, scaffold_level=2,
            pedagogical_strategy="Error explanation", fallback_reason=reason,
        )

    # ------------------------------------------------------------ concepts

    @classmethod
    def validate_and_format_simplification(
        cls, llm_text: str, concept_name: str, context: Optional[TutorContext] = None
    ) -> TutorResponse:
        text = remove_claims(withhold_solution(llm_text.strip(), 1, example_ok=True))
        if context:
            context.check_other_tasks(text)
        check_grounding(text, _codes(context))
        text, step = _end_with_step(text, f"Explain {concept_name} back in your own words, then try it in a small example.")
        return TutorResponse(
            success=True, is_fallback=False, content=text, actionable_next_step=step, scaffold_level=1,
            pedagogical_strategy="Analogy and short example",
        )

    @classmethod
    def get_fallback_simplification(
        cls, concept_name: str, reason: str = "Ollama unavailable", context: Optional[TutorContext] = None
    ) -> TutorResponse:
        context = context or TutorContext(student_id=0)
        text, step = _end_with_step(
            templates.simplification(context.concept_id, concept_name, context.learner),
            "Answer the check question in one sentence, then change the example and see what happens.",
        )
        return TutorResponse(
            success=True, is_fallback=True, content=text, actionable_next_step=step, scaffold_level=1,
            pedagogical_strategy="Analogy and short example", fallback_reason=reason,
        )

    # ------------------------------------------------------------ practice questions

    @staticmethod
    def parse_practice_questions(llm_text: str, target_concept: str) -> List[PracticeQuestionItem]:
        """
        Keep only questions that can be graded. The answer key feeds the mastery estimate, so an item with a missing
        or unknown key, or with repeated options, is dropped and never repaired by guessing.
        """
        cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", llm_text.strip())
        try:
            data = json.loads(cleaned)
        except ValueError as exc:
            raise UnusableReply(f"JSON parse error: {exc}") from exc
        if isinstance(data, dict):
            data = data.get("questions") or data.get("items") or ([data] if "prompt" in data else [])
        if not isinstance(data, list):
            raise UnusableReply("Expected a list of questions.")

        questions: List[PracticeQuestionItem] = []
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get("options"), list):
                continue
            options = [
                PracticeOption(id=str(o["id"]).strip(), text=str(o["text"]).strip())
                for o in item["options"]
                if isinstance(o, dict) and str(o.get("id") or "").strip() and str(o.get("text") or "").strip()
            ]
            ids = [o.id for o in options]
            key = str(item.get("correct_option_id") or "").strip()
            prompt = str(item.get("prompt") or "").strip()
            distinct = len(set(ids)) == len(ids) and len({o.text.lower() for o in options}) == len(options)
            snippet = item.get("sample_code_snippet")
            if not prompt or len(options) < 2 or not distinct or key not in ids or gives_answer_away(options, key, f"{prompt}\n{snippet}"):
                logger.warning("Dropped a generated practice question that could not be graded safely.")
                continue
            questions.append(
                PracticeQuestionItem(
                    question_id=str(item.get("question_id") or f"PQ-{target_concept[:3].upper()}-{len(questions) + 1:02d}"),
                    prompt=prompt,
                    options=options,
                    correct_option_id=key,
                    explanation=str(item.get("explanation") or "Compare each option with how the browser behaves."),
                    target_skill=target_concept,
                    difficulty=str(item.get("difficulty") or "Intermediate"),
                    sample_code_snippet=snippet if isinstance(snippet, str) and snippet.strip() else None,
                    source="tutor_model",
                )
            )
        if not questions:
            raise UnusableReply("No usable question in the model's reply.")
        return questions

    @classmethod
    def validate_and_format_practice_questions(cls, llm_text: str, target_concept: str) -> PracticeQuestionResponse:
        try:
            questions = cls.parse_practice_questions(llm_text, target_concept)
        except UnusableReply as exc:
            return cls.get_fallback_practice_questions(target_concept, reason=str(exc))
        return PracticeQuestionResponse(success=True, is_fallback=False, target_concept=target_concept, questions=questions)

    @classmethod
    def get_fallback_practice_questions(cls, target_concept: str, reason: str = "Ollama unavailable") -> PracticeQuestionResponse:
        """Question-bank items without a database, so they carry their own key. Used for previews and tests."""
        items = [
            PracticeQuestionItem(
                question_id=q["slug"],
                title=q["title"],
                prompt=q["prompt"],
                options=[PracticeOption(id=o["id"].upper(), text=o["text"]) for o in q["options"]],
                correct_option_id=",".join(c.upper() for c in q["correct"]),
                explanation=q["explanation"],
                target_skill=q["topic_code"],
                difficulty=q["difficulty"],
                format=q["format"],
                multi=q["format"] == "multi_select",
            )
            for concept in related_concepts(target_concept)
            for q in ASSESSMENT_ITEMS
            if q["topic_code"] == concept and q["format"] in CHOICE_FORMATS
        ]
        return PracticeQuestionResponse(
            success=True, is_fallback=True, target_concept=target_concept, questions=items[:5], fallback_reason=reason
        )


def related_concepts(concept_id: str) -> List[str]:
    """The concept, then its prerequisites (nearest first), then concepts that build on it, then the rest."""
    every = COURSE_TAXONOMY.list_ids()
    order, queue = [], [concept_id]
    while queue:
        current = queue.pop(0)
        if current in order or current not in every:
            continue
        order.append(current)
        queue += COURSE_TAXONOMY.get(current).prerequisites
    order += [c for c in every if c not in order and concept_id in COURSE_TAXONOMY.get(c).prerequisites]
    return order + [c for c in every if c not in order]
