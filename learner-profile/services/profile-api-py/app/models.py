import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, JSON, SmallInteger,
    String, Text, UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Student(Base):
    __tablename__ = "students"

    student_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    student_id_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str | None] = mapped_column(String(160), unique=True, nullable=True)
    program: Mapped[str] = mapped_column(String(120), default="B.E. CSE")
    year_of_study: Mapped[int] = mapped_column(SmallInteger, default=3)
    semester: Mapped[int] = mapped_column(SmallInteger, default=5)
    learning_background: Mapped[dict] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Course(Base):
    __tablename__ = "courses"

    course_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    active_version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    syllabus_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StudentEnrollment(Base):
    __tablename__ = "student_enrollments"

    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("students.student_id", ondelete="CASCADE"), primary_key=True)
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"), primary_key=True)
    enrolled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(24), default="ACTIVE")


class StudentOnboardingResponse(Base):
    __tablename__ = "student_onboarding_responses"
    __table_args__ = (UniqueConstraint("student_id", "course_id", name="uq_onboarding_stu_course"),)

    onboarding_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("students.student_id", ondelete="CASCADE"))
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"))
    prior_exposure: Mapped[str] = mapped_column(String(32), nullable=False)
    self_rated_understanding: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    challenging_concept_ids: Mapped[list] = mapped_column(JSON, default=list)
    primary_objective: Mapped[str] = mapped_column(String(40), nullable=False)
    target_proficiency: Mapped[str] = mapped_column(String(32), nullable=False)
    derived_target_mastery: Mapped[float] = mapped_column(Float, nullable=False)
    explanation_preference: Mapped[str] = mapped_column(String(32), nullable=False)
    preferred_materials: Mapped[list] = mapped_column(JSON, default=list)
    tutor_assistance_preference: Mapped[str] = mapped_column(String(32), nullable=False)
    daily_time_commitment: Mapped[str] = mapped_column(String(32), nullable=False)
    daily_minutes_budget: Mapped[int] = mapped_column(SmallInteger, default=30)
    diagnostic_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    baseline_source: Mapped[str] = mapped_column(String(24), default="SELF_REPORTED")
    self_vs_diagnostic_delta: Mapped[float | None] = mapped_column(Float, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    diagnostic_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Topic(Base):
    __tablename__ = "topics"

    topic_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    display_order: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class Concept(Base):
    __tablename__ = "concepts"

    concept_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"))
    topic_id: Mapped[str] = mapped_column(String(64), ForeignKey("topics.topic_id", ondelete="CASCADE"))
    dag_version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    difficulty: Mapped[int] = mapped_column(SmallInteger, default=2)
    target_mastery: Mapped[float] = mapped_column(Float, default=0.80)
    decay_lambda: Mapped[float] = mapped_column(Float, default=0.018)
    p_init: Mapped[float] = mapped_column(Float, default=0.25)
    p_learn: Mapped[float] = mapped_column(Float, default=0.20)
    p_slip: Mapped[float] = mapped_column(Float, default=0.10)
    p_guess: Mapped[float] = mapped_column(Float, default=0.20)
    learning_objectives: Mapped[list] = mapped_column(JSON, default=list)


class ConceptPrerequisite(Base):
    __tablename__ = "concept_prerequisites"

    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"), primary_key=True)
    from_concept_id: Mapped[str] = mapped_column(String(80), ForeignKey("concepts.concept_id", ondelete="CASCADE"), primary_key=True)
    to_concept_id: Mapped[str] = mapped_column(String(80), ForeignKey("concepts.concept_id", ondelete="CASCADE"), primary_key=True)
    weight: Mapped[float] = mapped_column(Float, default=0.80)
    kind: Mapped[str] = mapped_column(String(20), default="HARD_PREREQ")
    dag_version: Mapped[str] = mapped_column(String(32), default="1.0.0")


class LearningEvent(Base):
    __tablename__ = "learning_events"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("students.student_id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"), index=True)
    source_team: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    modality: Mapped[str] = mapped_column(String(24), nullable=False)
    normalized_score: Mapped[float] = mapped_column(Float, nullable=False)
    concept_attributions: Mapped[list] = mapped_column(JSON, nullable=False)
    evidence_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    artifact_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ConceptMasteryState(Base):
    __tablename__ = "concept_mastery_state"

    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("students.student_id", ondelete="CASCADE"), primary_key=True)
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"), primary_key=True)
    concept_id: Mapped[str] = mapped_column(String(80), ForeignKey("concepts.concept_id", ondelete="CASCADE"), primary_key=True)
    mastery_prob: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    tier: Mapped[str] = mapped_column(String(28), nullable=False)
    prereq_readiness: Mapped[float] = mapped_column(Float, default=1.0)
    prereq_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    blocking_prereq_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    tracer_plugin_id: Mapped[str] = mapped_column(String(48), default="pa-bkt-rust-v1")
    last_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class MasterySnapshot(Base):
    __tablename__ = "mastery_snapshots"

    snapshot_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("students.student_id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"), index=True)
    trigger_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    overall_progress_pct: Mapped[float] = mapped_column(Float, nullable=False)
    concept_scores_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MisconceptionRecord(Base):
    __tablename__ = "misconception_records"

    misconception_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    student_id: Mapped[str] = mapped_column(String(64), ForeignKey("students.student_id", ondelete="CASCADE"), index=True)
    course_id: Mapped[str] = mapped_column(String(64), ForeignKey("courses.course_id", ondelete="CASCADE"))
    concept_id: Mapped[str] = mapped_column(String(80), ForeignKey("concepts.concept_id", ondelete="CASCADE"))
    misconception_code: Mapped[str] = mapped_column(String(96), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="MEDIUM")
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    is_recurring: Mapped[bool] = mapped_column(Boolean, default=False)
    detected_by: Mapped[str] = mapped_column(String(32), default="TEAM_2_SVCE")
    evidence_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AiAgentApproval(Base):
    __tablename__ = "ai_agent_approvals"

    approval_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    temporal_workflow_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    course_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    proposal_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    tool_calls_json: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(24), default="PENDING_APPROVAL")
    reviewer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reviewer_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PluginRegistry(Base):
    __tablename__ = "plugin_registry"

    plugin_slot: Mapped[str] = mapped_column(String(64), primary_key=True)
    active_plugin_id: Mapped[str] = mapped_column(String(64), nullable=False)
    fallback_plugin_id: Mapped[str] = mapped_column(String(64), nullable=False)
    circuit_state: Mapped[str] = mapped_column(String(16), default="CLOSED")
    kill_switch_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
