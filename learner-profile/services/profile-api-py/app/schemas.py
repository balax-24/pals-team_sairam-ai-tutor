from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


class StudentCreate(BaseModel):
    student_id: str = Field(..., min_length=2, max_length=64)
    full_name: str = Field(..., min_length=1, max_length=160)
    email: str | None = None
    program: str = "B.E. Computer Science and Engineering"
    year_of_study: int = Field(default=3, ge=1, le=6)
    semester: int = Field(default=5, ge=1, le=12)
    course_ids: list[str] = Field(default_factory=lambda: ["CS301_WAD"])
    learning_background: dict = Field(default_factory=dict)


class StudentPatch(BaseModel):
    full_name: str | None = None
    program: str | None = None
    year_of_study: int | None = Field(default=None, ge=1, le=6)
    semester: int | None = Field(default=None, ge=1, le=12)
    learning_background: dict | None = None
    is_active: bool | None = None


class OnboardingSubmit(BaseModel):
    course_id: str
    prior_exposure: Literal["Never", "Basic exposure", "Completed a course", "Practical experience"]
    self_rated_understanding: int = Field(..., ge=1, le=5)
    challenging_concept_ids: list[str] = Field(default_factory=list)
    primary_objective: Literal[
        "Understand concepts", "Improve grades", "Prepare for exams", "Develop practical skills", "Project work"
    ]
    target_proficiency: Literal["Basic understanding", "Application", "Advanced problem-solving", "Mastery"]
    explanation_preference: Literal["Step-by-step", "Real-world examples", "Theory first", "Practical demonstrations"]
    preferred_materials: list[Literal["Text", "Diagrams", "Videos", "Interactive exercises"]] = Field(
        default_factory=lambda: ["Interactive exercises"]
    )
    tutor_assistance_preference: Literal[
        "Give hints", "Explain step-by-step", "Show similar examples", "Provide complete solution"
    ]
    daily_time_commitment: Literal["15 min", "30 min", "1 hour", "More than 1 hour per day"]


class DiagnosticAnswer(BaseModel):
    question_id: str
    concept_id: str
    selected_index: int = Field(..., ge=0, le=10)


class DiagnosticBaselineSubmit(BaseModel):
    course_id: str
    answers: list[DiagnosticAnswer] = Field(..., min_length=1)


class ConceptObjectiveIn(BaseModel):
    id: str
    bloom_level: Literal["Remember", "Understand", "Apply", "Analyze", "Evaluate", "Create"]
    text: str
    expected_competency: str = ""


class TopicIn(BaseModel):
    topic_id: str
    name: str
    order: int = Field(..., ge=1)


class ConceptIn(BaseModel):
    concept_id: str
    topic_id: str
    name: str
    description: str = ""
    difficulty: int = Field(default=2, ge=1, le=5)
    target_mastery: float = Field(default=0.80, ge=0.50, le=0.98)
    decay_lambda: float = Field(default=0.018, gt=0.0, le=0.25)
    p_init: float = Field(default=0.25, ge=0.01, le=0.95)
    p_learn: float = Field(default=0.20, ge=0.01, le=0.90)
    p_slip: float = Field(default=0.10, ge=0.01, le=0.45)
    p_guess: float = Field(default=0.20, ge=0.01, le=0.45)
    learning_objectives: list[ConceptObjectiveIn] = Field(default_factory=list)


class PrereqEdgeIn(BaseModel):
    from_concept: str = Field(..., alias="from")
    to_concept: str = Field(..., alias="to")
    weight: float = Field(default=0.80, gt=0.0, le=1.0)
    kind: Literal["HARD_PREREQ", "SOFT_PREREQ", "CO_REQ"] = "HARD_PREREQ"

    model_config = {"populate_by_name": True}


class CourseDagPayload(BaseModel):
    course_id: str
    title: str
    version: str = "1.0.0"
    topics: list[TopicIn]
    concepts: list[ConceptIn]
    prerequisites: list[PrereqEdgeIn]


class CourseCreate(BaseModel):
    course_id: str = Field(..., min_length=2, max_length=64)
    title: str
    description: str = ""


class ConceptAttributionIn(BaseModel):
    concept_id: str
    weight: float = Field(..., gt=0.0, le=1.0)


def counts_toward_mastery(evidence: dict | None) -> bool:
    """Work done with help is kept in the history, but it is not evidence of what the student can do alone."""
    return (evidence or {}).get("assisted") is not True


class LearningEventIn(BaseModel):
    idempotency_key: str = Field(..., min_length=4, max_length=160)
    student_id: str
    course_id: str
    source_team: Literal["TEAM_1_SAIRAM", "TEAM_2_SVCE", "TEAM_3_KCG", "PORTAL_UI", "SEED_LOADER"]
    event_type: str
    modality: Literal["onboarding_diagnostic", "quiz", "assignment", "project", "lab", "diagnostic", "tutor_check"]
    occurred_at: datetime
    normalized_score: float = Field(..., ge=0.0, le=1.0)
    concept_attributions: list[ConceptAttributionIn] = Field(..., min_length=1)
    evidence: dict = Field(default_factory=dict)
    artifact_uri: str | None = None


class ApprovalDecisionIn(BaseModel):
    reviewer_id: str = "instructor_admin"
    reviewer_notes: str = ""
    edited_proposal: dict | None = None


class PluginPatchIn(BaseModel):
    active_plugin_id: str | None = None
    kill_switch_enabled: bool | None = None
    simulate_failure: bool | None = None
