"""FastAPI router for Phase 3 auth, lessons, hidden-test challenges, progressive hints, tutor, algorithms, analytics, and evaluation."""

from fastapi import APIRouter, Header, Query, Response, status

from packages.schema.adaptive import (
    AlgorithmDemoSpec,
    AlgorithmSimulateRequest,
    AlgorithmSimulationResponse,
    AnalyticsDashboardResponse,
    AttemptRecord,
    AttemptSubmissionResponse,
    AuthResponse,
    AuthUserInfo,
    BenchmarkRequest,
    BenchmarkResponse,
    ChallengeValidationReport,
    CohortAssignmentRequest,
    ConceptMasteryState,
    ConsentUpdateRequest,
    CreateLearnerRequest,
    CurriculumResponse,
    ExplainCircuitRequest,
    ExplainCircuitResponse,
    GenerateChallengeRequest,
    GeneratedChallengePublicRecord,
    HintRequest,
    HintResponse,
    InstructorAnalyticsResponse,
    LearnerProfileResponse,
    LearnerSummary,
    LessonListItem,
    LessonProgressUpdateRequest,
    LessonProgressUpdateResponse,
    LoginRequest,
    MisconceptionDiagnosis,
    ParticipantGovernanceStatus,
    Phase3ExperimentsResponse,
    RecommendationResponse,
    RegisterRequest,
    RepairCircuitRequest,
    RepairCircuitResponse,
    ReplayEvaluationMetrics,
    ResearchDatasetBundle,
    ResearchDatasetImportResponse,
    ResearchDatasetSummary,
    ResearchEvaluationReport,
    ResearchExperimentsRequest,
    ResearchExportRequest,
    ResearchImportRequest,
    RetentionCleanupRecord,
    RetentionCleanupRequest,
    RoleInviteCreatedResponse,
    RoleInviteCreateRequest,
    RoleInviteSummary,
    SolutionRequest,
    SolutionResponse,
    SubmitAttemptRequest,
    TaskSpecSummary,
    TutorAskRequest,
    TutorAskResponse,
    ValidateChallengeRequest,
    WorkspaceCreateRequest,
    WorkspaceRecord,
)
from packages.schema.api import ErrorResponse
from services.api.adaptive.algorithms import ALGORITHMS_BY_ID, list_algorithms, run_algorithm_demo
from services.api.adaptive.auth import (
    get_demo_learner_id,
    is_demo_learner_allowed,
    is_strict_auth_enabled,
)
from services.api.adaptive.challenges import (
    to_public_challenge_record,
    validate_custom_challenge_request,
)
from services.api.adaptive.curriculum import get_curriculum_response
from services.api.adaptive.evaluation import (
    evaluate_learner_replay,
    run_all_phase3_experiments,
    run_baseline_benchmark,
)
from services.api.adaptive.service import AdaptiveLearningService
from services.api.adaptive.storage import LearnerStorage
from services.api.errors import PlatformError
from services.api.research.experiments import run_stage6_research_evaluation
from services.api.research.pipeline import export_research_dataset, import_research_dataset
from services.api.research.retention import run_retention_cleanup

adaptive_router = APIRouter()


def get_storage() -> LearnerStorage:
    return LearnerStorage()


def get_service() -> AdaptiveLearningService:
    return AdaptiveLearningService(storage=get_storage())


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise PlatformError("syntax", "Missing or invalid Authorization: Bearer token.", status_code=401)
    return authorization[7:].strip()


def _optional_user_from_header(
    authorization: str | None,
    storage: LearnerStorage,
) -> AuthUserInfo | None:
    if authorization and authorization.strip():
        token = _extract_bearer_token(authorization)
        return storage.get_user_from_token(token)
    return None


def _is_demo_allowed_for(learner_id: str) -> bool:
    return is_demo_learner_allowed() and learner_id == get_demo_learner_id()


def _authorize_learner_access(
    learner_id: str,
    authorization: str | None,
    storage: LearnerStorage,
    *,
    write: bool = True,
) -> AuthUserInfo | None:
    """Enforce ownership checks when authenticated and strict Bearer auth when configured."""
    user = _optional_user_from_header(authorization, storage)
    if user is not None:
        if write:
            if user.learner_id != learner_id and user.role != "admin":
                raise PlatformError(
                    "syntax",
                    f"Forbidden: you do not have permission to modify learner '{learner_id}'.",
                    status_code=403,
                )
        else:
            if user.learner_id != learner_id and user.role not in {"instructor", "researcher", "admin"}:
                raise PlatformError(
                    "syntax",
                    f"Forbidden: you do not have permission to access learner '{learner_id}'.",
                    status_code=403,
                )
        return user

    if is_strict_auth_enabled() and not _is_demo_allowed_for(learner_id):
        raise PlatformError(
            "syntax",
            "Authentication required: provide a valid Authorization Bearer token.",
            status_code=401,
        )
    return None


def _require_research_staff(
    authorization: str | None,
    storage: LearnerStorage,
) -> AuthUserInfo:
    token = _extract_bearer_token(authorization)
    user = storage.get_user_from_token(token)
    if user.role not in {"instructor", "researcher", "admin"}:
        raise PlatformError(
            "syntax",
            "Instructor, researcher, or admin role required.",
            status_code=403,
        )
    return user


def _require_admin(
    authorization: str | None,
    storage: LearnerStorage,
) -> AuthUserInfo:
    token = _extract_bearer_token(authorization)
    user = storage.get_user_from_token(token)
    if user.role != "admin":
        raise PlatformError("syntax", "Admin role required.", status_code=403)
    return user


def _resolve_learner_id(
    learner_id: str | None,
    authorization: str | None,
    storage: LearnerStorage,
    *,
    write: bool = True,
) -> str:
    user = _optional_user_from_header(authorization, storage)
    if user is not None:
        resolved = learner_id or user.learner_id
        _authorize_learner_access(resolved, authorization, storage, write=write)
        return resolved
    if learner_id:
        _authorize_learner_access(learner_id, authorization, storage, write=write)
        return learner_id
    raise PlatformError("syntax", "Provide learner_id or a valid Bearer token.", status_code=401)


# --- Authentication & Session Management ---


@adaptive_router.post(
    "/auth/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["auth"],
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def register(request: RegisterRequest) -> AuthResponse:
    """Register a user account, create a persistent learner profile, and issue a session token."""
    return get_storage().register_user(request)


@adaptive_router.post(
    "/auth/login",
    response_model=AuthResponse,
    tags=["auth"],
    responses={401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def login(request: LoginRequest) -> AuthResponse:
    """Authenticate an existing user and issue a signed bearer token."""
    return get_storage().authenticate_user(request)


@adaptive_router.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["auth"],
    responses={401: {"model": ErrorResponse}},
)
def logout(authorization: str | None = Header(default=None)) -> Response:
    """Revoke the current bearer session."""
    token = _extract_bearer_token(authorization)
    get_storage().revoke_session_from_token(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@adaptive_router.get(
    "/auth/me",
    response_model=AuthUserInfo,
    tags=["auth"],
    responses={401: {"model": ErrorResponse}},
)
def auth_me(authorization: str | None = Header(default=None)) -> AuthUserInfo:
    """Return the currently authenticated user account."""
    token = _extract_bearer_token(authorization)
    return get_storage().get_user_from_token(token)


@adaptive_router.post(
    "/auth/invites",
    response_model=RoleInviteCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["auth"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def create_role_invite(
    request: RoleInviteCreateRequest,
    authorization: str | None = Header(default=None),
) -> RoleInviteCreatedResponse:
    """Create a privileged registration invite code (admin role required)."""
    storage = get_storage()
    admin = _require_admin(authorization, storage)
    return storage.create_role_invite(
        role=request.role,
        created_by=admin.username,
        max_uses=request.max_uses,
        ttl_hours=request.ttl_hours,
    )


@adaptive_router.get(
    "/auth/invites",
    response_model=list[RoleInviteSummary],
    tags=["auth"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def list_role_invites(authorization: str | None = Header(default=None)) -> list[RoleInviteSummary]:
    """List privileged role invites (admin role required)."""
    storage = get_storage()
    _require_admin(authorization, storage)
    return storage.list_role_invites()


@adaptive_router.delete(
    "/auth/invites/{invite_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["auth"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def revoke_role_invite(
    invite_id: str,
    authorization: str | None = Header(default=None),
) -> Response:
    """Revoke a privileged registration invite code (admin role required)."""
    storage = get_storage()
    _require_admin(authorization, storage)
    storage.revoke_role_invite(invite_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Structured Quantum Lessons (Feature Group A1) ---


@adaptive_router.get("/lessons", response_model=list[LessonListItem], tags=["lessons"])
def list_lessons(
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> list[LessonListItem]:
    """List structured 6-stage lessons with optional persisted progress."""
    storage = get_storage()
    resolved = learner_id
    if resolved is not None:
        _authorize_learner_access(resolved, authorization, storage, write=False)
    else:
        user = _optional_user_from_header(authorization, storage)
        if user is not None:
            resolved = user.learner_id
    return AdaptiveLearningService(storage=storage).list_lessons_with_progress(learner_id=resolved)


@adaptive_router.get(
    "/lessons/{lesson_id}",
    response_model=LessonListItem,
    tags=["lessons"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_lesson(
    lesson_id: str,
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> LessonListItem:
    """Return a single structured lesson with math formulas, demo circuit, and quiz questions (no answers leaked)."""
    storage = get_storage()
    resolved = learner_id
    if resolved is not None:
        _authorize_learner_access(resolved, authorization, storage, write=False)
    else:
        user = _optional_user_from_header(authorization, storage)
        if user is not None:
            resolved = user.learner_id
    return AdaptiveLearningService(storage=storage).get_lesson_detail(lesson_id, learner_id=resolved)


@adaptive_router.post(
    "/lessons/{lesson_id}/progress",
    response_model=LessonProgressUpdateResponse,
    tags=["lessons"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def update_lesson_progress(
    lesson_id: str,
    request: LessonProgressUpdateRequest,
    authorization: str | None = Header(default=None),
) -> LessonProgressUpdateResponse:
    """Record lesson stage completion and grade lesson quiz answers server-side."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(request.learner_id, authorization, storage, write=True)
    return AdaptiveLearningService(storage=storage).update_lesson_progress(
        lesson_id, resolved_id, request
    )


# --- Curriculum, Secret-Isolated Challenges & Progressive Hints (Feature Group B) ---


@adaptive_router.get("/curriculum", response_model=CurriculumResponse, tags=["adaptive"])
def get_curriculum(
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> CurriculumResponse:
    """Return all 9 Quantum Computing concepts and client-safe task summaries (hidden tests & solutions excluded)."""
    storage = get_storage()
    resolved = learner_id
    if resolved is not None:
        _authorize_learner_access(resolved, authorization, storage, write=False)
    else:
        user = _optional_user_from_header(authorization, storage)
        if user is not None:
            resolved = user.learner_id
    extra = [t.to_public_summary(expose_hints=False) for t in storage.list_generated_tasks(learner_id=resolved)]
    return get_curriculum_response(extra_tasks=extra)


@adaptive_router.get(
    "/curriculum/tasks/{task_id}",
    response_model=TaskSpecSummary,
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def get_task(task_id: str) -> TaskSpecSummary:
    """Return client-safe challenge metadata (hidden test cases and reference solutions stay server-side)."""
    return get_service().resolve_task(task_id).to_public_summary(expose_hints=False)


@adaptive_router.post(
    "/learning/challenges/generate",
    response_model=GeneratedChallengePublicRecord,
    status_code=status.HTTP_201_CREATED,
    tags=["challenges"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def generate_challenge(
    request: GenerateChallengeRequest,
    authorization: str | None = Header(default=None),
) -> GeneratedChallengePublicRecord:
    """Synthesize a personalized quantum challenge, validate with AerSimulator, and return client-safe payload."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    resolved_id = request.learner_id or (user.learner_id if user is not None else None)
    if resolved_id is not None:
        _authorize_learner_access(resolved_id, authorization, storage, write=True)
    effective_req = request.model_copy(update={"learner_id": resolved_id}) if resolved_id != request.learner_id else request
    internal_record = AdaptiveLearningService(storage=storage).generate_challenge_for_learner(effective_req)
    return to_public_challenge_record(internal_record)


@adaptive_router.post(
    "/learning/challenges/validate",
    response_model=ChallengeValidationReport,
    tags=["challenges"],
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def validate_challenge(request: ValidateChallengeRequest) -> ChallengeValidationReport:
    """Validate any proposed circuit or assessment challenge against schema and AerSimulator."""
    return validate_custom_challenge_request(request)


@adaptive_router.post(
    "/learning/challenges/{task_id}/hint",
    response_model=HintResponse,
    tags=["challenges"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def request_progressive_hint(
    task_id: str,
    request: HintRequest,
    authorization: str | None = Header(default=None),
) -> HintResponse:
    """Reveal a progressive hint (level 1-3) and log hint usage for transparent scoring."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    resolved_id = request.learner_id or (user.learner_id if user is not None else None)
    if resolved_id is not None:
        _authorize_learner_access(resolved_id, authorization, storage, write=True)
    effective_req = request.model_copy(update={"learner_id": resolved_id}) if resolved_id != request.learner_id else request
    return AdaptiveLearningService(storage=storage).request_hint(task_id, effective_req)


@adaptive_router.post(
    "/learning/challenges/{task_id}/solution",
    response_model=SolutionResponse,
    tags=["challenges"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def reveal_challenge_solution(
    task_id: str,
    request: SolutionRequest,
    authorization: str | None = Header(default=None),
) -> SolutionResponse:
    """Reveal the reference solution only after passing, 2+ attempts, or requesting all 3 hints."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    resolved_id = request.learner_id or (user.learner_id if user is not None else None)
    if resolved_id is not None:
        _authorize_learner_access(resolved_id, authorization, storage, write=False)
    return AdaptiveLearningService(storage=storage).reveal_solution(task_id, resolved_id)


@adaptive_router.post(
    "/learning/challenges/evaluate",
    response_model=AttemptSubmissionResponse,
    tags=["challenges"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def evaluate_challenge_alias(
    request: SubmitAttemptRequest,
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> AttemptSubmissionResponse:
    """Section 10 convenience alias for submitting and evaluating a challenge attempt."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(learner_id, authorization, storage, write=True)
    return AdaptiveLearningService(storage=storage).submit_attempt(resolved_id, request)


# --- Deterministic AI Quantum Tutor (Feature Group C) ---


@adaptive_router.post(
    "/tutor/explain-circuit",
    response_model=ExplainCircuitResponse,
    tags=["tutor"],
    responses={422: {"model": ErrorResponse}},
)
def tutor_explain_circuit(request: ExplainCircuitRequest) -> ExplainCircuitResponse:
    """Generate a simulator-grounded step-by-step explanation of every gate in a circuit."""
    return get_service().explain_circuit_request(request)


@adaptive_router.post(
    "/tutor/ask",
    response_model=TutorAskResponse,
    tags=["tutor"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def tutor_ask(
    request: TutorAskRequest,
    authorization: str | None = Header(default=None),
) -> TutorAskResponse:
    """Answer a learner question with full circuit, simulator, lesson, and mastery context."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    resolved_id = request.learner_id or (user.learner_id if user is not None else None)
    if resolved_id is not None:
        _authorize_learner_access(resolved_id, authorization, storage, write=False)
    effective_req = request.model_copy(update={"learner_id": resolved_id}) if resolved_id != request.learner_id else request
    return AdaptiveLearningService(storage=storage).ask_tutor(effective_req)


@adaptive_router.post(
    "/tutor/repair",
    response_model=RepairCircuitResponse,
    tags=["tutor"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def tutor_repair_circuit(
    request: RepairCircuitRequest,
    authorization: str | None = Header(default=None),
) -> RepairCircuitResponse:
    """Propose and verify a circuit repair or optimization against AerSimulator behavioral equivalence or task constraints."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    resolved_id = request.learner_id or (user.learner_id if user is not None else None)
    if resolved_id is not None:
        _authorize_learner_access(resolved_id, authorization, storage, write=False)
    effective_req = request.model_copy(update={"learner_id": resolved_id}) if resolved_id != request.learner_id else request
    return AdaptiveLearningService(storage=storage).repair_circuit_request(effective_req)


# --- Quantum Algorithm Library (Feature Group F & A3) ---


@adaptive_router.get("/algorithms", response_model=list[AlgorithmDemoSpec], tags=["algorithms"])
def get_algorithms(
    q: str | None = Query(default=None),
    difficulty_tier: str | None = Query(default=None),
) -> list[AlgorithmDemoSpec]:
    """Search and list the 8 interactive quantum algorithm demonstrations."""
    return list_algorithms(query=q, difficulty_tier=difficulty_tier)


@adaptive_router.get(
    "/algorithms/{algorithm_id}",
    response_model=AlgorithmDemoSpec,
    tags=["algorithms"],
    responses={404: {"model": ErrorResponse}},
)
def get_algorithm(algorithm_id: str) -> AlgorithmDemoSpec:
    """Return full mathematical background, circuit schema, and source code for an algorithm."""
    alg = ALGORITHMS_BY_ID.get(algorithm_id)
    if alg is None:
        raise PlatformError("not_found", f"Algorithm '{algorithm_id}' not found.", status_code=404)
    return alg


@adaptive_router.post(
    "/algorithms/{algorithm_id}/simulate",
    response_model=AlgorithmSimulationResponse,
    tags=["algorithms"],
    responses={404: {"model": ErrorResponse}},
)
def simulate_algorithm(
    algorithm_id: str,
    request: AlgorithmSimulateRequest,
) -> AlgorithmSimulationResponse:
    """Run an algorithm demonstration with optional parameters/noise and return step-by-step explanations."""
    return run_algorithm_demo(algorithm_id, request)


# --- Learner Profiles, Mastery, Misconceptions & Analytics ---


@adaptive_router.post(
    "/learners",
    response_model=LearnerProfileResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_learner(
    request: CreateLearnerRequest,
    authorization: str | None = Header(default=None),
) -> LearnerProfileResponse:
    """Create and persist a new learner profile with initialized concept mastery states."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    if user is not None:
        if user.role != "admin" and user.learner_id != request.learner_id:
            raise PlatformError(
                "syntax",
                "Forbidden: authenticated learners cannot create profiles for other learners.",
                status_code=403,
            )
    elif is_strict_auth_enabled() and not _is_demo_allowed_for(request.learner_id):
        raise PlatformError(
            "syntax",
            "Authentication required: use /v1/auth/register or provide an admin Bearer token.",
            status_code=401,
        )
    return storage.create_learner(request)


@adaptive_router.get("/learners", response_model=list[LearnerSummary], tags=["adaptive"])
def list_learners(authorization: str | None = Header(default=None)) -> list[LearnerSummary]:
    """List persisted learners (filtered to own/demo learner for non-privileged users)."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    all_items = storage.list_learners()
    if user is not None:
        if user.role in {"instructor", "researcher", "admin"}:
            return all_items
        return [item for item in all_items if item.learner_id == user.learner_id]
    if is_strict_auth_enabled():
        if is_demo_learner_allowed():
            demo_id = get_demo_learner_id()
            return [item for item in all_items if item.learner_id == demo_id]
        raise PlatformError(
            "syntax",
            "Authentication required to list learners.",
            status_code=401,
        )
    return all_items


@adaptive_router.get(
    "/learners/profile",
    response_model=LearnerProfileResponse,
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_learner_profile_alias(
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> LearnerProfileResponse:
    """Retrieve profile for authenticated user or authorized ?learner_id."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(learner_id, authorization, storage, write=False)
    return storage.get_learner_profile(resolved_id)


@adaptive_router.get(
    "/learners/mastery",
    response_model=list[ConceptMasteryState],
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_learner_mastery_alias(
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> list[ConceptMasteryState]:
    """Retrieve concept mastery list."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(learner_id, authorization, storage, write=False)
    return storage.get_concept_mastery_states(resolved_id)


@adaptive_router.get(
    "/learners/{learner_id}",
    response_model=LearnerProfileResponse,
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_learner(
    learner_id: str,
    authorization: str | None = Header(default=None),
) -> LearnerProfileResponse:
    """Get a persisted learner profile with full 9-concept mastery breakdown."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=False)
    return storage.get_learner_profile(learner_id)


@adaptive_router.delete(
    "/learners/{learner_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def delete_learner(
    learner_id: str,
    authorization: str | None = Header(default=None),
) -> Response:
    """Delete a persisted learner and all associated logs."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=True)
    storage.delete_learner(learner_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@adaptive_router.post(
    "/learners/{learner_id}/attempts",
    response_model=AttemptSubmissionResponse,
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def submit_attempt(
    learner_id: str,
    request: SubmitAttemptRequest,
    authorization: str | None = Header(default=None),
) -> AttemptSubmissionResponse:
    """Grade circuit/code/assessment submission with visible+hidden tests, diagnose misconceptions, update mastery, and recommend."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=True)
    return AdaptiveLearningService(storage=storage).submit_attempt(learner_id, request)


@adaptive_router.get(
    "/learners/{learner_id}/attempts",
    response_model=list[AttemptRecord],
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def list_attempts(
    learner_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    authorization: str | None = Header(default=None),
) -> list[AttemptRecord]:
    """Return chronological attempt logs, rule traces, and detected misconceptions for a learner."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=False)
    return storage.get_attempts(learner_id, limit=limit)


@adaptive_router.get(
    "/learners/{learner_id}/misconceptions",
    response_model=list[MisconceptionDiagnosis],
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def list_misconceptions(
    learner_id: str,
    include_resolved: bool = Query(default=True),
    authorization: str | None = Header(default=None),
) -> list[MisconceptionDiagnosis]:
    """Return detected quantum misconceptions and corrective recommendations for a learner."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=False)
    return storage.get_misconceptions(learner_id, include_resolved=include_resolved)


@adaptive_router.get(
    "/learners/{learner_id}/recommendations",
    response_model=RecommendationResponse,
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_recommendations(
    learner_id: str,
    limit: int = Query(default=5, ge=1, le=20),
    persist: bool = Query(default=True),
    as_of: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> RecommendationResponse:
    """Compute transparent rule-based recommendations across lessons, challenges, revisions, and algorithms."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=False)
    return AdaptiveLearningService(storage=storage).get_recommendations(
        learner_id, limit=limit, persist=persist, as_of=as_of
    )


@adaptive_router.get(
    "/learners/{learner_id}/analytics",
    response_model=AnalyticsDashboardResponse,
    tags=["analytics"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_analytics(
    learner_id: str,
    authorization: str | None = Header(default=None),
) -> AnalyticsDashboardResponse:
    """Return aggregated learner analytics for dashboard charts and timelines."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=False)
    return AdaptiveLearningService(storage=storage).get_analytics_dashboard(learner_id)


@adaptive_router.get(
    "/instructor/analytics",
    response_model=InstructorAnalyticsResponse,
    tags=["analytics"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def get_instructor_analytics(
    authorization: str | None = Header(default=None),
) -> InstructorAnalyticsResponse:
    """Return privacy-preserving cohort analytics; requires instructor, researcher, or admin role."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return storage.get_instructor_analytics()


# --- Consent Governance, Anonymized Research Pipeline & Stage 6 Experiments ---


@adaptive_router.get(
    "/learners/{learner_id}/consent",
    response_model=ParticipantGovernanceStatus,
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_learner_consent(
    learner_id: str,
    authorization: str | None = Header(default=None),
) -> ParticipantGovernanceStatus:
    """Inspect participant research consent, cohort, and withdrawal governance status."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=False)
    return storage.get_participant_governance(learner_id)


@adaptive_router.put(
    "/learners/{learner_id}/consent",
    response_model=ParticipantGovernanceStatus,
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def update_learner_consent(
    learner_id: str,
    request: ConsentUpdateRequest,
    authorization: str | None = Header(default=None),
) -> ParticipantGovernanceStatus:
    """Record explicit participant consent, refusal, or withdrawal (owner or admin only)."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=True)
    return storage.update_participant_consent(learner_id, request)


@adaptive_router.post(
    "/research/participants/{learner_id}/cohort",
    response_model=ParticipantGovernanceStatus,
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def assign_participant_cohort(
    learner_id: str,
    request: CohortAssignmentRequest,
    authorization: str | None = Header(default=None),
) -> ParticipantGovernanceStatus:
    """Assign cohort_type and study_condition metadata without altering participant consent status."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return storage.assign_participant_cohort(learner_id, request)


@adaptive_router.post(
    "/research/datasets/export",
    response_model=ResearchDatasetBundle,
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def export_research_bundle(
    request: ResearchExportRequest,
    authorization: str | None = Header(default=None),
) -> ResearchDatasetBundle:
    """Export consent-screened, pseudonymized learning and development datasets."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return export_research_dataset(storage, request)


@adaptive_router.post(
    "/research/datasets/import",
    response_model=ResearchDatasetImportResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["research"],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
def import_research_bundle(
    request: ResearchImportRequest,
    authorization: str | None = Header(default=None),
) -> ResearchDatasetImportResponse:
    """Validate and store a previously exported versioned research dataset bundle."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return import_research_dataset(storage, request)


@adaptive_router.get(
    "/research/datasets",
    response_model=list[ResearchDatasetSummary],
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def list_research_bundles(
    authorization: str | None = Header(default=None),
) -> list[ResearchDatasetSummary]:
    """List imported research datasets and provenance summaries."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return storage.list_imported_research_datasets()


@adaptive_router.get(
    "/research/datasets/{dataset_id}",
    response_model=ResearchDatasetBundle,
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_research_bundle(
    dataset_id: str,
    authorization: str | None = Header(default=None),
) -> ResearchDatasetBundle:
    """Retrieve a validated imported research dataset bundle."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return storage.get_imported_research_dataset(dataset_id)


@adaptive_router.post(
    "/research/experiments",
    response_model=ResearchEvaluationReport,
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def run_research_experiments_endpoint(
    request: ResearchExperimentsRequest,
    authorization: str | None = Header(default=None),
) -> ResearchEvaluationReport:
    """Run reproducible Stage 6 Experiments 1-4 on synthetic, imported, or consented live cohorts."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return run_stage6_research_evaluation(request, storage=storage)


@adaptive_router.post(
    "/research/retention/run",
    response_model=RetentionCleanupRecord,
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def trigger_research_retention_cleanup(
    request: RetentionCleanupRequest,
    authorization: str | None = Header(default=None),
) -> RetentionCleanupRecord:
    """Execute or dry-run automated research telemetry retention enforcement (staff only)."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return run_retention_cleanup(storage, request)


@adaptive_router.get(
    "/research/retention/logs",
    response_model=list[RetentionCleanupRecord],
    tags=["research"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}},
)
def list_research_retention_logs(
    limit: int = Query(default=50, ge=1, le=500),
    authorization: str | None = Header(default=None),
) -> list[RetentionCleanupRecord]:
    """List auditable research retention cleanup logs (staff only)."""
    storage = get_storage()
    _require_research_staff(authorization, storage)
    return storage.list_retention_cleanup_logs(limit=limit)


# --- Research Evaluation & Experiments ---


@adaptive_router.get(
    "/learners/{learner_id}/evaluation",
    response_model=ReplayEvaluationMetrics,
    tags=["evaluation"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def evaluate_learner(
    learner_id: str,
    authorization: str | None = Header(default=None),
) -> ReplayEvaluationMetrics:
    """Replay persisted learner attempt logs to compute calibration metrics (Rule-Based + BKT) and verify determinism."""
    storage = get_storage()
    _authorize_learner_access(learner_id, authorization, storage, write=False)
    return evaluate_learner_replay(learner_id, storage)


@adaptive_router.post(
    "/adaptive/baseline-benchmark",
    response_model=BenchmarkResponse,
    tags=["evaluation"],
)
def benchmark_baseline(request: BenchmarkRequest) -> BenchmarkResponse:
    """Run Experiment 1 comparing rule_based_adaptive, bkt_adaptive, fixed_linear_curriculum, and random_selection."""
    return run_baseline_benchmark(
        num_learners=request.num_learners,
        steps_per_learner=request.steps_per_learner,
        seed=request.seed,
    )


@adaptive_router.post(
    "/adaptive/experiments",
    response_model=Phase3ExperimentsResponse,
    tags=["evaluation"],
)
def run_experiments(request: BenchmarkRequest) -> Phase3ExperimentsResponse:
    """Run all Section 11 Phase 3 research experiments."""
    return run_all_phase3_experiments(
        num_learners=request.num_learners,
        steps_per_learner=request.steps_per_learner,
        seed=request.seed,
    )


# --- Persistent Workspaces ---


@adaptive_router.get("/workspaces", response_model=list[WorkspaceRecord], tags=["workspaces"])
def list_workspaces(
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> list[WorkspaceRecord]:
    """List saved circuit/code workspaces from persistent SQLite storage with ownership checks."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    if user is not None:
        resolved = learner_id or user.learner_id
        if user.role in {"instructor", "researcher", "admin"} and learner_id is None:
            return storage.list_workspaces(learner_id=None)
        _authorize_learner_access(resolved, authorization, storage, write=False)
        return storage.list_workspaces(learner_id=resolved)
    if is_strict_auth_enabled():
        if learner_id and _is_demo_allowed_for(learner_id):
            return storage.list_workspaces(learner_id=learner_id)
        if learner_id is None and is_demo_learner_allowed():
            return storage.list_workspaces(learner_id=get_demo_learner_id())
        raise PlatformError("syntax", "Authentication required to list workspaces.", status_code=401)
    return storage.list_workspaces(learner_id=learner_id)


@adaptive_router.post(
    "/workspaces",
    response_model=WorkspaceRecord,
    status_code=status.HTTP_201_CREATED,
    tags=["workspaces"],
    responses={401: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def create_workspace(
    request: WorkspaceCreateRequest,
    authorization: str | None = Header(default=None),
) -> WorkspaceRecord:
    """Persist a saved circuit/code workspace."""
    storage = get_storage()
    user = _optional_user_from_header(authorization, storage)
    if user is not None:
        resolved = request.learner_id or user.learner_id
        _authorize_learner_access(resolved, authorization, storage, write=True)
        effective_req = request.model_copy(update={"learner_id": resolved}) if resolved != request.learner_id else request
        return storage.create_workspace(effective_req)
    if is_strict_auth_enabled():
        if request.learner_id and _is_demo_allowed_for(request.learner_id):
            return storage.create_workspace(request)
        raise PlatformError("syntax", "Authentication required to save workspaces.", status_code=401)
    return storage.create_workspace(request)
