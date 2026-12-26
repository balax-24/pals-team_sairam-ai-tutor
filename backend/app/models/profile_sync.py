"""
Which attempts have been sent to Team 1's learner profile service.
"""

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer
from app.core.database import Base


class ProfileSync(Base):
    """One row per attempt that needs no further sending. `accepted` is False if the service refused it for good."""

    __tablename__ = "profile_sync"

    attempt_id = Column(Integer, ForeignKey("attempts.id", ondelete="CASCADE"), primary_key=True)
    accepted = Column(Boolean, default=True, nullable=False)
    sent_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
