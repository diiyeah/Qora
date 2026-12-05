"""FastAPI router for Phase 3 auth, persistent learner profiles, misconceptions, challenges, recommendations, analytics, and evaluation."""

from fastapi import APIRouter, Header, Query, Response, status

from packages.schema.adaptive import (
    AnalyticsDashboardResponse,
    AttemptRecord,
    AttemptSubmissionResponse,
    AuthResponse,
    AuthUserInfo,
    BenchmarkRequest,
    BenchmarkResponse,
    ChallengeValidationReport,
    ConceptMasteryState,
    CreateLearnerRequest,
    CurriculumResponse,
    GenerateChallengeRequest,
    GeneratedChallengeRecord,
    LearnerProfileResponse,
    LearnerSummary,
    LoginRequest,
    MisconceptionDiagnosis,
    Phase3ExperimentsResponse,
    RecommendationResponse,
    RegisterRequest,
    ReplayEvaluationMetrics,
    SubmitAttemptRequest,
    TaskSpecSummary,
    ValidateChallengeRequest,
    WorkspaceCreateRequest,
    WorkspaceRecord,
)
from packages.schema.api import ErrorResponse
from services.api.adaptive.challenges import validate_custom_challenge_request
from services.api.adaptive.curriculum import get_curriculum_response
from services.api.adaptive.evaluation import (
    evaluate_learner_replay,
    run_all_phase3_experiments,
    run_baseline_benchmark,
)
from services.api.adaptive.service import AdaptiveLearningService
from services.api.adaptive.storage import LearnerStorage
from services.api.errors import PlatformError

adaptive_router = APIRouter()


def get_storage() -> LearnerStorage:
    return LearnerStorage()


def get_service() -> AdaptiveLearningService:
    return AdaptiveLearningService(storage=get_storage())


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise PlatformError("syntax", "Missing or invalid Authorization: Bearer token.", status_code=401)
    return authorization[7:].strip()


def _resolve_learner_id(
    learner_id: str | None,
    authorization: str | None,
    storage: LearnerStorage,
) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        user = storage.get_user_from_token(authorization[7:].strip())
        return learner_id or user.learner_id
    if learner_id:
        return learner_id
    raise PlatformError("syntax", "Provide learner_id or a valid Bearer token.", status_code=401)


# --- Authentication & Session Management (Section 10 & 13) ---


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
    """Authenticate an existing learner and issue a signed bearer token."""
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


# --- Curriculum & Challenges ---


@adaptive_router.get("/curriculum", response_model=CurriculumResponse, tags=["adaptive"])
def get_curriculum(learner_id: str | None = Query(default=None)) -> CurriculumResponse:
    """Return all 9 Quantum Computing concepts, prerequisites, curated tasks, and generated challenges."""
    extra = [t.summary for t in get_storage().list_generated_tasks(learner_id=learner_id)]
    return get_curriculum_response(extra_tasks=extra)


@adaptive_router.get(
    "/curriculum/tasks/{task_id}",
    response_model=TaskSpecSummary,
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def get_task(task_id: str) -> TaskSpecSummary:
    """Return details and starter circuit/code for a curated or generated task."""
    return get_service().resolve_task(task_id).summary


@adaptive_router.post(
    "/learning/challenges/generate",
    response_model=GeneratedChallengeRecord,
    status_code=status.HTTP_201_CREATED,
    tags=["challenges"],
    responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def generate_challenge(request: GenerateChallengeRequest) -> GeneratedChallengeRecord:
    """Synthesize a personalized quantum challenge and validate it deterministically with AerSimulator."""
    return get_service().generate_challenge_for_learner(request)


@adaptive_router.post(
    "/learning/challenges/validate",
    response_model=ChallengeValidationReport,
    tags=["challenges"],
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def validate_challenge(request: ValidateChallengeRequest) -> ChallengeValidationReport:
    """Validate any proposed circuit or assessment challenge against schema and AerSimulator."""
    return validate_custom_challenge_request(request)


# --- Learner Profiles, Mastery, Misconceptions & Analytics ---


@adaptive_router.post(
    "/learners",
    response_model=LearnerProfileResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["adaptive"],
    responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def create_learner(request: CreateLearnerRequest) -> LearnerProfileResponse:
    """Create and persist a new learner profile with initialized concept mastery states."""
    return get_storage().create_learner(request)


@adaptive_router.get("/learners", response_model=list[LearnerSummary], tags=["adaptive"])
def list_learners() -> list[LearnerSummary]:
    """List all persisted learners and their current mastery progress."""
    return get_storage().list_learners()


@adaptive_router.get(
    "/learners/profile",
    response_model=LearnerProfileResponse,
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_learner_profile_alias(
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> LearnerProfileResponse:
    """Section 13 convenience alias: retrieve profile for authenticated user or ?learner_id."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(learner_id, authorization, storage)
    return storage.get_learner_profile(resolved_id)


@adaptive_router.get(
    "/learners/mastery",
    response_model=list[ConceptMasteryState],
    tags=["adaptive"],
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def get_learner_mastery_alias(
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> list[ConceptMasteryState]:
    """Section 13 convenience alias: retrieve concept mastery list."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(learner_id, authorization, storage)
    return storage.get_concept_mastery_states(resolved_id)


@adaptive_router.get(
    "/learners/{learner_id}",
    response_model=LearnerProfileResponse,
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def get_learner(learner_id: str) -> LearnerProfileResponse:
    """Get a persisted learner profile with full 9-concept mastery breakdown."""
    return get_storage().get_learner_profile(learner_id)


@adaptive_router.delete(
    "/learners/{learner_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def delete_learner(learner_id: str) -> Response:
    """Delete a persisted learner and all associated logs."""
    get_storage().delete_learner(learner_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@adaptive_router.post(
    "/learners/{learner_id}/attempts",
    response_model=AttemptSubmissionResponse,
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def submit_attempt(learner_id: str, request: SubmitAttemptRequest) -> AttemptSubmissionResponse:
    """Grade circuit/code/assessment submission, diagnose misconceptions, update mastery, and recommend next tasks."""
    return get_service().submit_attempt(learner_id, request)


@adaptive_router.get(
    "/learners/{learner_id}/attempts",
    response_model=list[AttemptRecord],
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def list_attempts(
    learner_id: str,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[AttemptRecord]:
    """Return chronological attempt logs, rule traces, and detected misconceptions for a learner."""
    return get_storage().get_attempts(learner_id, limit=limit)


@adaptive_router.get(
    "/learners/{learner_id}/misconceptions",
    response_model=list[MisconceptionDiagnosis],
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def list_misconceptions(
    learner_id: str,
    include_resolved: bool = Query(default=True),
) -> list[MisconceptionDiagnosis]:
    """Return detected quantum misconceptions and corrective recommendations for a learner."""
    return get_storage().get_misconceptions(learner_id, include_resolved=include_resolved)


@adaptive_router.get(
    "/learners/{learner_id}/recommendations",
    response_model=RecommendationResponse,
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def get_recommendations(
    learner_id: str,
    limit: int = Query(default=5, ge=1, le=20),
    persist: bool = Query(default=True),
    as_of: str | None = Query(default=None),
) -> RecommendationResponse:
    """Compute transparent rule-based task recommendations on top of persisted learner data & misconceptions."""
    return get_service().get_recommendations(learner_id, limit=limit, persist=persist, as_of=as_of)


@adaptive_router.get(
    "/learners/{learner_id}/analytics",
    response_model=AnalyticsDashboardResponse,
    tags=["adaptive"],
    responses={404: {"model": ErrorResponse}},
)
def get_analytics(learner_id: str) -> AnalyticsDashboardResponse:
    """Return aggregated learner analytics for dashboard charts and timelines."""
    return get_service().get_analytics_dashboard(learner_id)


# --- Research Evaluation & Experiments 1-4 ---


@adaptive_router.get(
    "/learners/{learner_id}/evaluation",
    response_model=ReplayEvaluationMetrics,
    tags=["evaluation"],
    responses={404: {"model": ErrorResponse}},
)
def evaluate_learner(learner_id: str) -> ReplayEvaluationMetrics:
    """Replay persisted learner attempt logs to compute calibration metrics (Rule-Based + BKT) and verify determinism."""
    return evaluate_learner_replay(learner_id, get_storage())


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
    """Run all 4 Phase 3 research experiments (Adaptive Effectiveness, Misconception Detection, Challenge Validation, Recommendation Quality)."""
    return run_all_phase3_experiments(
        num_learners=request.num_learners,
        steps_per_learner=request.steps_per_learner,
        seed=request.seed,
    )


# --- Persistent Workspaces ---


@adaptive_router.get("/workspaces", response_model=list[WorkspaceRecord], tags=["workspaces"])
def list_workspaces(learner_id: str | None = Query(default=None)) -> list[WorkspaceRecord]:
    """List saved circuit/code workspaces from persistent SQLite storage."""
    return get_storage().list_workspaces(learner_id=learner_id)


@adaptive_router.post(
    "/workspaces",
    response_model=WorkspaceRecord,
    status_code=status.HTTP_201_CREATED,
    tags=["workspaces"],
    responses={404: {"model": ErrorResponse}},
)
def create_workspace(request: WorkspaceCreateRequest) -> WorkspaceRecord:
    """Persist a saved circuit/code workspace."""
    return get_storage().create_workspace(request)
