"""
Tutor chat: wording and memory for follow-up questions.

A turn is one learner message and one reply, stored as an `InteractionEvent` in the shared tables. The server rebuilds
the conversation from there and never takes it from the browser, so a learner cannot put words in the tutor's mouth.
Level limits, logging and guardrails are the same as for hints.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.ai_tutor import templates
from app.ai_tutor.guardrails import SolutionWithheld, UnusableReply, check_grounding, remove_claims, reveals_solution, withhold_solution
from app.ai_tutor.ollama_client import ModelUnavailable, OllamaClient, ask_model, ollama_client
from app.ai_tutor.prompt_templates import CHAT_INSTRUCTION, build_chat_prompt
from app.ai_tutor.response_validator import _codes, _end_with_step
from app.ai_tutor.schemas import TutorContext, TutorResponse
from app.core.logging import logger
from app.models.interaction_event import InteractionEvent

EVENT_TYPE = "tutor_chat"
TURNS_KEPT = 50
TURNS_IN_PROMPT = 4
# The reply gets one next step of its own, so a list of them written by the model is dropped.
_STEP_LIST = re.compile(r"\n[#*\s]*next steps?[*:\s]*\n(?:[ \t]*(?:\d+[.)]|[-*])[^\n]*(?:\n|\Z))+", re.IGNORECASE)


@dataclass
class Turn:
    conversation_id: str
    concept_id: Optional[str]
    activity_id: Optional[int]
    message: str
    reply: str
    level: int
    is_fallback: bool
    at: Optional[datetime] = None

    def as_event(self, student_id: int, topic_id: Optional[int]) -> InteractionEvent:
        return InteractionEvent(
            student_id=student_id,
            event_type=EVENT_TYPE,
            entity_type="topic" if topic_id else None,
            entity_id=topic_id,
            event_payload=json.dumps({k: v for k, v in vars(self).items() if k != "at"}),
        )


def load_turns(db: Optional[Session], student_id: int) -> List[Turn]:
    """The learner's own recent turns, oldest first."""
    if db is None:
        return []
    rows = (
        db.query(InteractionEvent)
        .filter(InteractionEvent.student_id == student_id, InteractionEvent.event_type == EVENT_TYPE)
        .order_by(InteractionEvent.id.desc())
        .limit(TURNS_KEPT)
        .all()
    )
    return [Turn(**json.loads(r.event_payload), at=r.timestamp) for r in reversed(rows)]


def _without_repeats(text: str) -> str:
    """Small models can loop. Cut the reply at the first paragraph it has already written."""
    seen, kept = set(), []
    for paragraph in re.split(r"\n{2,}", text):
        key = re.sub(r"\W+", " ", paragraph).strip().lower()
        if len(key) > 40 and key in seen:
            break
        seen.add(key)
        kept.append(paragraph)
    joined = "\n\n".join(kept)
    return joined if joined.count("```") % 2 == 0 else joined.rpartition("```")[0].rstrip()


class ChatResponder:
    def __init__(self, client: Optional[OllamaClient] = None):
        self.client = client or ollama_client

    async def reply(
        self, context: TutorContext, message: str, conversation: List[Turn], task: str = "", earlier_replies: str = ""
    ) -> TutorResponse:
        """`earlier_replies` is what the tutor already said about this task, in any conversation."""
        level = context.scaffold_level
        # The model can get facts wrong, so a matching course note is shown word for word under its answer.
        asked = f"{conversation[-1].message if conversation else ''} {message}"
        note = None if task else templates.note_for(context.concept_id, asked)
        step = (
            templates.next_step(level, context.learner.state)
            if task
            else "Put it in your own words, then ask about anything that is still unclear."
        )
        try:
            text = await ask_model(
                self.client,
                build_chat_prompt(context, message, [(t.message, t.reply) for t in conversation[-TURNS_IN_PROMPT:]], task, note),
                system_instruction=CHAT_INSTRUCTION,
                temperature=0.1,  # factual answers matter more than variety
                max_output_tokens=700 if level >= 4 else 350,
            )
            known = f"{context.starter_code}\n{context.current_code}"
            text = withhold_solution(_without_repeats(text.strip()), level, context.reference_solution, known, example_ok=not task)
            if (
                level < 5
                and not reveals_solution(earlier_replies, context.reference_solution, known)  # a worked solution was already shown
                and reveals_solution(f"{earlier_replies}\n{text}", context.reference_solution, known)
            ):
                raise SolutionWithheld("Together with earlier replies this would complete the solution.")
            text = remove_claims(_STEP_LIST.sub("\n", text))
            if note:
                text = f"{text}\n\n**From the course notes:** {note}"
            context.check_other_tasks(text)
            check_grounding(text, _codes(context))
            fallback, reason = False, None
        except (ModelUnavailable, UnusableReply) as exc:
            logger.warning(f"Chat fallback: {exc}")
            withheld = isinstance(exc, SolutionWithheld)
            text, fallback, reason = self._notes(context, conversation, bool(task), withheld), True, str(exc)
        text, step = _end_with_step(text, step)
        return TutorResponse(
            success=True,
            is_fallback=fallback,
            content=text,
            actionable_next_step=step,
            scaffold_level=level,
            pedagogical_strategy=f"L{level}: {context.learner.strategy.name}",
            fallback_reason=reason,
        )

    @staticmethod
    def _notes(context: TutorContext, conversation: List[Turn], about_task: bool, withheld: bool) -> str:
        """Says plainly why the question was not answered, and changes from turn to turn."""
        turn = len(conversation)
        opening = (
            "I cannot show you the full answer to a task you are still working on, but I can help you get there."
            if withheld
            else "I cannot answer that one directly right now, so here is something from the course notes."
        )
        if about_task and conversation and conversation[-1].is_fallback and conversation[-1].level == context.scaffold_level:
            body = f"Let us take one small part. {templates.basics(context.concept_id)[3]}\n\nTell me what you think, or submit another attempt to open up more help."
        elif about_task:
            body = templates.hint(
                context.concept_id, context.scaffold_level, context.learner, context.detected_rules,
                context.starter_code, context.reference_solution,
            )
        elif turn == 0:
            body = templates.simplification(context.concept_id, context.topic, context.learner)
        elif turn == 1:
            body = templates.common_slip(context.concept_id)
        else:
            body = f"Check yourself: {templates.basics(context.concept_id)[3]}\n\nA practice question on this concept may help more than another explanation."
        return f"{opening}\n\n{body}"
