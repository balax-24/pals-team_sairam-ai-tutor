"""
What the tutor noticed (GB-05): concepts a learner keeps asking for help with.

Derived from the shared intervention log, so there is no separate table. The format is a proposal until Teams 2 and 3
agree on it. These are observations about help requests. They are not a diagnosis and do not touch mastery.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Dict, List

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.ai_tutor.learner_policy import _utc
from app.models.activity import Activity
from app.models.attempt import Attempt
from app.models.intervention import Intervention
from app.models.topic import Topic

REPEATED_HELP = 3


class TutorObservation(BaseModel):
    learner_id: int
    concept_id: str
    concept_name: str
    help_requests: int
    highest_level: int
    last_help_at: datetime
    solved_since_help: bool
    repeated_requests: bool


def observe(db: Session, student_id: int, days: int = 14) -> List[TutorObservation]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    by_topic: Dict[int, List[Intervention]] = defaultdict(list)
    for row in (
        db.query(Intervention).filter(Intervention.student_id == student_id, Intervention.scaffolding_tier > 0).all()
    ):
        # A long chat is one request for help, so its follow-ups are not counted again.
        if _utc(row.created_at) >= since and row.intervention_type != "chat_follow_up":
            by_topic[row.topic_id].append(row)

    observations = []
    for topic in db.query(Topic).filter(Topic.id.in_(list(by_topic))).all():
        rows = by_topic[topic.id]
        last = max(_utc(r.created_at) for r in rows)
        solved = any(
            _utc(completed) > last
            for (completed,) in db.query(Attempt.completed_at)
            .join(Activity, Attempt.activity_id == Activity.id)
            .filter(Attempt.student_id == student_id, Activity.topic_id == topic.id, Attempt.is_correct == True)  # noqa: E712
            .all()
        )
        observations.append(
            TutorObservation(
                learner_id=student_id,
                concept_id=topic.code,
                concept_name=topic.name,
                help_requests=len(rows),
                highest_level=max(r.scaffolding_tier for r in rows),
                last_help_at=last,
                solved_since_help=solved,
                repeated_requests=len(rows) >= REPEATED_HELP and not solved,
            )
        )
    return sorted(observations, key=lambda o: (not o.repeated_requests, -o.help_requests))
