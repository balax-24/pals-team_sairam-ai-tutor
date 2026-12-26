"""
Web and Mobile Application Development AI Tutoring Schemas.
Pydantic contracts for context representation, pedagogical requests, and validated responses.
"""

from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel, Field

from app.ai_tutor.guardrails import SolutionWithheld, reveals_solution
from app.ai_tutor.learner_policy import TutoringState

MAX_CODE = 50_000
MAX_TEXT = 4_000


class CodeExecutionEvidence(BaseModel):
    """Execution or static validation evidence from Web runner / HTML/CSS validator."""

    has_evidence: bool = Field(default=False, description="True if validation or execution evidence exists")
    status: Optional[str] = Field(default=None, description="Validation Error, Runtime Error, Wrong Answer, Accepted")
    stdout: Optional[str] = None
    stderr: Optional[str] = None
    exit_code: Optional[int] = None
    failed_test_case: Optional[Dict[str, Any]] = None


class TutorContext(BaseModel):
    """
    Comprehensive context bundle required by the AI tutor.
    Contains curricular location, cognitive state, code, and validation/execution evidence.
    """

    student_id: int
    subject: str = Field(default="Web and Mobile Application Development")
    unit: str = Field(default="Module 1: Web Foundations and HTML5")
    topic: str = Field(default="HTML Forms")
    subtopic: Optional[str] = Field(default="Accessible Forms, Labels, and Validation")
    estimated_mastery: Dict[str, float] = Field(default_factory=dict, description="Concept ID to probability mapping")
    mastery_level_label: str = Field(default="Developing", description="Novice, Developing, Competent, Mastered")
    previous_errors: List[str] = Field(default_factory=list, description="Recent error logs")
    previous_assistance: List[str] = Field(default_factory=list, description="Recent scaffolding interventions")
    scaffold_level: int = Field(default=1, ge=0, le=5, description="Scaffolding tier L0 to L5")
    current_code: str = Field(default="", description="Student HTML/CSS/JavaScript/SQL code")
    execution_evidence: CodeExecutionEvidence = Field(default_factory=CodeExecutionEvidence)
    confirmed_misconceptions: List[str] = Field(default_factory=list, description="Repeated on 2+ tasks. Possible misconceptions until faculty confirm them")
    candidate_misconceptions: List[str] = Field(default_factory=list, description="Unconfirmed single-occurrence slips")
    concept_id: str = Field(default="html_forms", description="Team 1 concept id")
    detected_rules: List[Dict[str, Any]] = Field(default_factory=list, description="Team 2 rules that fired on this code or error")
    learner: TutoringState = Field(default_factory=TutoringState, exclude=True)
    profile_notes: List[str] = Field(default_factory=list, description="How to teach this learner, from their Team 1 profile")
    # Used to check replies. Never put into a prompt below L5.
    starter_code: str = Field(default="", exclude=True, repr=False)
    reference_solution: str = Field(default="", exclude=True, repr=False)
    # (solution, starter) of tasks on this concept the learner has not solved. A general explanation must not solve them.
    open_tasks: List[Tuple[str, str]] = Field(default_factory=list, exclude=True, repr=False)

    def check_other_tasks(self, text: str) -> None:
        if any(reveals_solution(text, solution, starter) for solution, starter in self.open_tasks):
            raise SolutionWithheld("The model's reply solved a task the learner has not finished.")


class TutorResponse(BaseModel):
    """Standardized validated response produced by AI tutoring interfaces."""

    success: bool
    is_fallback: bool
    content: str
    actionable_next_step: Optional[str] = None
    scaffold_level: int
    pedagogical_strategy: str
    fallback_reason: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class HintRequest(BaseModel):
    """Request payload for Socratic hint generation."""

    student_id: int
    topic_id: Optional[int] = None
    activity_id: Optional[int] = None
    scaffold_level: Optional[int] = Field(
        default=None, ge=0, le=5, description="Preferred level. The learner never gets more than their allowed level."
    )
    current_code: str = Field(max_length=MAX_CODE)
    execution_status: Optional[str] = Field(default=None, max_length=100)
    compiler_error: Optional[str] = Field(default=None, max_length=MAX_TEXT)
    runtime_error: Optional[str] = Field(default=None, max_length=MAX_TEXT)
    failing_input: Optional[str] = Field(default=None, max_length=MAX_TEXT)


class ChatRequest(BaseModel):
    """One chat message. The conversation so far is kept on the server."""

    student_id: int
    message: str = Field(min_length=1, max_length=1000)
    conversation_id: Optional[str] = Field(default=None, max_length=64, description="From the previous reply; omit to start")
    activity_id: Optional[int] = Field(default=None, description="Set when the learner is asking about a coding task")
    concept: Optional[str] = Field(default=None, max_length=200)
    current_code: str = Field(default="", max_length=MAX_CODE)


class ChatTurn(BaseModel):
    message: str
    reply: str
    scaffold_level: int
    is_fallback: bool
    at: Optional[datetime] = None


class ChatConversation(BaseModel):
    conversation_id: Optional[str] = None
    concept_id: Optional[str] = None
    turns: List[ChatTurn] = Field(default_factory=list)


class ErrorExplanationRequest(BaseModel):
    """Request payload for code/validator error explanation."""

    student_id: int
    topic_id: Optional[int] = None
    activity_id: Optional[int] = None
    code: str = Field(max_length=MAX_CODE)
    compiler_error: Optional[str] = Field(default=None, max_length=MAX_TEXT)
    runtime_error: Optional[str] = Field(default=None, max_length=MAX_TEXT)
    failing_test_details: Optional[Dict[str, Any]] = None


class ConceptSimplificationRequest(BaseModel):
    """Request payload for simplifying a Web & Mobile concept."""

    student_id: int
    concept_name: str = Field(min_length=1, max_length=200)
    student_question: Optional[str] = Field(default=None, max_length=1000)
    target_analogy_domain: Optional[str] = Field(default="everyday_real_world", max_length=100)


class PracticeOption(BaseModel):
    id: str
    text: str


class PracticeQuestionItem(BaseModel):
    question_id: str
    prompt: str
    options: List[PracticeOption]
    correct_option_id: Optional[str] = Field(default=None, description="Withheld when activity_id is set; the server grades it")
    explanation: str = Field(default="", description="Withheld when activity_id is set; returned after answering")
    target_skill: str
    difficulty: str  # Beginner, Intermediate, Advanced
    sample_code_snippet: Optional[str] = None
    activity_id: Optional[int] = Field(default=None, description="Answer with POST /attempts using this id")
    title: str = "Practice question"
    format: str = "mcq"
    multi: bool = False
    source: str = Field(default="question_bank", description="question_bank | tutor_model")


class PracticeQuestionRequest(BaseModel):
    """Request payload for generating personalized practice questions."""

    student_id: int
    topic_id: Optional[int] = None
    target_concept: Optional[str] = Field(
        default=None, max_length=200, description="Leave empty to follow next_priorities from the knowledge-gap report"
    )
    difficulty: Optional[str] = Field(default="Intermediate", max_length=30)
    count: int = Field(default=1, ge=1, le=5)


class PracticeQuestionResponse(BaseModel):
    success: bool
    is_fallback: bool
    target_concept: str
    questions: List[PracticeQuestionItem]
    target_concepts: List[str] = Field(default_factory=list)
    selection_reason: str = ""
    fallback_reason: Optional[str] = None
