"""
Adaptive Tutoring and AI Scaffolding Routes (Web and Mobile Application Development).
Integrates the Ollama-based AI Tutoring infrastructure with progressive scaffolding and
Web/Mobile misconception diagnosis backed by `ml_models`.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.ai_tutor import (
    ConceptSimplificationRequest,
    ErrorExplanationRequest,
    HintRequest,
    PracticeQuestionRequest,
    PracticeQuestionResponse,
    TutorResponse,
    tutor_orchestrator,
)
from app.ai_tutor.schemas import ChatConversation, ChatRequest
from app.ai_tutor.learner_profile import LearnerProfile, load_profile
from app.ai_tutor.observations import TutorObservation, observe
from app.content.web_misconceptions import get_default_web_rules
from app.core.auth import get_auth_learner_id, resolve_learner
from app.core.database import get_db
from app.intelligence.misconception_engine import MisconceptionEngine
from app.schemas.intelligence import (
    DiagnosisRequest,
    DiagnosisResponse,
    MisconceptionItem,
    ScaffoldingHintResponse,
    ScaffoldingRequest,
)
from app.utilities.response import ApiResponse, success_response

router = APIRouter()
diagnostic_engine = MisconceptionEngine(rules=get_default_web_rules())


# ==========================================
# 1. AI Tutor Health Endpoint
# ==========================================
@router.get("/health", response_model=ApiResponse[Dict[str, Any]], summary="AI Tutoring subsystem status")
async def get_ai_tutor_health():
    """Returns the operational status of the Ollama and AI Tutoring subsystem."""
    health_data = await tutor_orchestrator.get_health_status()
    return success_response(data=health_data, message="AI Tutor health retrieved")


# ==========================================
# 2. Socratic Hint Generation Interface
# ==========================================
@router.post("/hint", response_model=ApiResponse[TutorResponse], summary="Generate scaffold-aligned Socratic hint")
async def request_socratic_hint(
    payload: HintRequest,
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    payload.student_id = resolve_learner(auth_id, payload.student_id)
    """
    Generates a single actionable hint aligned with the student's scaffold level (L1-L5).
    Falls back to deterministic Web/Mobile scaffolding if Ollama is unconfigured or unreachable.
    """
    response = await tutor_orchestrator.provide_scaffolded_hint(request=payload, db=db)
    return success_response(
        data=response,
        message=f"Level {response.scaffold_level} hint generated {'(Fallback)' if response.is_fallback else '(AI)'}",
    )


# ==========================================
# 3. Code Error Explanation Interface
# ==========================================
@router.post("/explain-error", response_model=ApiResponse[TutorResponse], summary="Explain Web/Mobile code or validator error")
async def explain_code_error(
    payload: ErrorExplanationRequest,
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    payload.student_id = resolve_learner(auth_id, payload.student_id)
    """Explains verified validation/runtime errors without inventing hallucinations."""
    response = await tutor_orchestrator.explain_code_error(request=payload, db=db)
    return success_response(
        data=response,
        message="Error explanation generated",
    )


# ==========================================
# 4. Concept Simplification Interface
# ==========================================
@router.post("/simplify-concept", response_model=ApiResponse[TutorResponse], summary="Simplify Web & Mobile concept with analogy")
async def simplify_web_concept(
    payload: ConceptSimplificationRequest,
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    payload.student_id = resolve_learner(auth_id, payload.student_id)
    """Simplifies a Web/Mobile development concept using real-world analogies and minimal HTML/CSS/JS examples."""
    response = await tutor_orchestrator.simplify_concept(request=payload, db=db)
    return success_response(
        data=response,
        message=f"Concept '{payload.concept_name}' simplified",
    )


# ==========================================
# 5. Practice Question Generation Interface
# ==========================================
@router.post("/practice-questions", response_model=ApiResponse[PracticeQuestionResponse], summary="Generate targeted practice questions")
async def generate_targeted_practice(
    payload: PracticeQuestionRequest,
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    payload.student_id = resolve_learner(auth_id, payload.student_id)
    """Generates structured formative Web & Mobile questions targeting student gaps."""
    response = await tutor_orchestrator.generate_targeted_practice(request=payload, db=db)
    return success_response(
        data=response,
        message=f"Generated {len(response.questions)} practice question(s)",
    )


# ==========================================
# 6. Legacy Scaffolding Route (Backwards Compatibility)
# ==========================================
@router.post("/scaffold", response_model=ApiResponse[ScaffoldingHintResponse], summary="Request progressive scaffolding hint")
async def get_scaffolding_hint(
    payload: ScaffoldingRequest,
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    payload.learner_id = resolve_learner(auth_id, payload.learner_id)
    """Older shape of `/hint`. It follows the same level rules, so it cannot be used to skip levels."""
    hint = await tutor_orchestrator.provide_scaffolded_hint(
        request=HintRequest(
            student_id=payload.learner_id,
            activity_id=payload.problem_id,
            scaffold_level=payload.requested_level,
            current_code=payload.current_code,
            compiler_error=payload.compiler_error,
            failing_input=payload.failing_test_input,
        ),
        db=db,
    )
    return success_response(
        data=ScaffoldingHintResponse(
            level=hint.scaffold_level,
            title=f"Level {hint.scaffold_level} hint",
            hint_text=hint.content,
            is_llm_generated=not hint.is_fallback,
            pedagogical_strategy=hint.pedagogical_strategy,
        ),
        message=f"Level {hint.scaffold_level} hint generated",
    )


# ==========================================
# Tutor chat
# ==========================================
@router.post("/chat", response_model=ApiResponse[TutorResponse], summary="Ask the tutor a follow-up question")
async def chat(payload: ChatRequest, db: Session = Depends(get_db), auth_id: Optional[int] = Depends(get_auth_learner_id)):
    payload.student_id = resolve_learner(auth_id, payload.student_id)
    return success_response(data=await tutor_orchestrator.answer_chat(payload, db), message="Tutor replied")


@router.get("/chat", response_model=ApiResponse[ChatConversation], summary="The learner's latest conversation")
def latest_chat(
    student_id: Optional[int] = None,
    activity_id: Optional[int] = None,
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    data = tutor_orchestrator.latest_conversation(db, resolve_learner(auth_id, student_id), activity_id)
    return success_response(data=data, message=f"{len(data.turns)} turn(s)")


# ==========================================
# Tutor observations (GB-05, proposed format)
# ==========================================
@router.get("/observations", response_model=ApiResponse[List[TutorObservation]], summary="Concepts the learner keeps asking about")
def get_observations(
    student_id: Optional[int] = None,
    days: int = Query(default=14, ge=1, le=90),
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    data = observe(db, resolve_learner(auth_id, student_id), days)
    return success_response(data=data, message=f"{len(data)} concept(s) with tutor help in the last {days} day(s)")


# ==========================================
# Learner profile (Team 1)
# ==========================================
@router.get("/learner-profile", response_model=ApiResponse[LearnerProfile], summary="What the tutor knows from the learner's Team 1 profile")
async def get_learner_profile(
    student_id: Optional[int] = None,
    db: Session = Depends(get_db),
    auth_id: Optional[int] = Depends(get_auth_learner_id),
):
    data = await load_profile(db, resolve_learner(auth_id, student_id))
    return success_response(data=data, message=f"Learner profile: {data.status}")


# ==========================================
# 7. Cognitive Misconception Diagnosis Route
# ==========================================
@router.post("/diagnose", response_model=ApiResponse[DiagnosisResponse], summary="Diagnose Web & Mobile code patterns")
def diagnose_code(payload: DiagnosisRequest, auth_id: Optional[int] = Depends(get_auth_learner_id)):
    """Evaluates student code and validator/runtime errors against the Web & Mobile diagnostic rule catalog."""
    diagnosed = diagnostic_engine.diagnose(
        code=payload.code,
        compiler_error=payload.compiler_error or "",
        runtime_error=payload.failing_test_input or "",
    )

    items = [
        MisconceptionItem(
            rule_code=d["rule_code"],
            name=d["name"],
            severity=d["severity"],
            explanation=d["explanation"],
            suggested_remedy=d["suggested_remedy"],
        )
        for d in diagnosed
    ]

    tier_rec = 1
    if any(item.severity == "Critical" for item in items):
        tier_rec = 2

    return success_response(
        data=DiagnosisResponse(
            misconceptions_detected=items,
            detected_count=len(items),
            recommended_scaffolding_tier=tier_rec,
        ),
        message=f"Diagnosed {len(items)} Web/Mobile issue(s)",
    )
