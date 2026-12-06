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
    ConceptMasteryState,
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
    Phase3ExperimentsResponse,
    RecommendationResponse,
    RegisterRequest,
    ReplayEvaluationMetrics,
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


# --- Structured Quantum Lessons (Feature Group A1) ---


@adaptive_router.get("/lessons", response_model=list[LessonListItem], tags=["lessons"])
def list_lessons(learner_id: str | None = Query(default=None)) -> list[LessonListItem]:
    """List structured 6-stage lessons with optional persisted progress."""
    return get_service().list_lessons_with_progress(learner_id=learner_id)


@adaptive_router.get(
    "/lessons/{lesson_id}",
    response_model=LessonListItem,
    tags=["lessons"],
    responses={404: {"model": ErrorResponse}},
)
def get_lesson(lesson_id: str, learner_id: str | None = Query(default=None)) -> LessonListItem:
    """Return a single structured lesson with math formulas, demo circuit, and quiz questions (no answers leaked)."""
    return get_service().get_lesson_detail(lesson_id, learner_id=learner_id)


@adaptive_router.post(
    "/lessons/{lesson_id}/progress",
    response_model=LessonProgressUpdateResponse,
    tags=["lessons"],
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)
def update_lesson_progress(
    lesson_id: str,
    request: LessonProgressUpdateRequest,
    authorization: str | None = Header(default=None),
) -> LessonProgressUpdateResponse:
    """Record lesson stage completion and grade lesson quiz answers server-side."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(request.learner_id, authorization, storage)
    return AdaptiveLearningService(storage=storage).update_lesson_progress(
        lesson_id, resolved_id, request
    )


# --- Curriculum, Secret-Isolated Challenges & Progressive Hints (Feature Group B) ---


@adaptive_router.get("/curriculum", response_model=CurriculumResponse, tags=["adaptive"])
def get_curriculum(learner_id: str | None = Query(default=None)) -> CurriculumResponse:
    """Return all 9 Quantum Computing concepts and client-safe task summaries (hidden tests & solutions excluded)."""
    extra = [t.to_public_summary(expose_hints=False) for t in get_storage().list_generated_tasks(learner_id=learner_id)]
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
    responses={404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
def generate_challenge(request: GenerateChallengeRequest) -> GeneratedChallengePublicRecord:
    """Synthesize a personalized quantum challenge, validate with AerSimulator, and return client-safe payload."""
    internal_record = get_service().generate_challenge_for_learner(request)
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
    responses={404: {"model": ErrorResponse}},
)
def request_progressive_hint(task_id: str, request: HintRequest) -> HintResponse:
    """Reveal a progressive hint (level 1-3) and log hint usage for transparent scoring."""
    return get_service().request_hint(task_id, request)


@adaptive_router.post(
    "/learning/challenges/{task_id}/solution",
    response_model=SolutionResponse,
    tags=["challenges"],
    responses={404: {"model": ErrorResponse}},
)
def reveal_challenge_solution(task_id: str, request: SolutionRequest) -> SolutionResponse:
    """Reveal the reference solution only after passing, 2+ attempts, or requesting all 3 hints."""
    return get_service().reveal_solution(task_id, request.learner_id)


@adaptive_router.post(
    "/learning/challenges/evaluate",
    response_model=AttemptSubmissionResponse,
    tags=["challenges"],
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def evaluate_challenge_alias(
    request: SubmitAttemptRequest,
    learner_id: str | None = Query(default=None),
    authorization: str | None = Header(default=None),
) -> AttemptSubmissionResponse:
    """Section 10 convenience alias for submitting and evaluating a challenge attempt."""
    storage = get_storage()
    resolved_id = _resolve_learner_id(learner_id, authorization, storage)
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
    responses={422: {"model": ErrorResponse}},
)
def tutor_ask(request: TutorAskRequest) -> TutorAskResponse:
    """Answer a learner question with full circuit, simulator, lesson, and mastery context."""
    return get_service().ask_tutor(request)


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
    """Retrieve profile for authenticated user or ?learner_id."""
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
    """Retrieve concept mastery list."""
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
    """Grade circuit/code/assessment submission with visible+hidden tests, diagnose misconceptions, update mastery, and recommend."""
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
    """Compute transparent rule-based recommendations across lessons, challenges, revisions, and algorithms."""
    return get_service().get_recommendations(learner_id, limit=limit, persist=persist, as_of=as_of)


@adaptive_router.get(
    "/learners/{learner_id}/analytics",
    response_model=AnalyticsDashboardResponse,
    tags=["analytics"],
    responses={404: {"model": ErrorResponse}},
)
def get_analytics(learner_id: str) -> AnalyticsDashboardResponse:
    """Return aggregated learner analytics for dashboard charts and timelines."""
    return get_service().get_analytics_dashboard(learner_id)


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
    token = _extract_bearer_token(authorization)
    storage = get_storage()
    user = storage.get_user_from_token(token)
    if user.role not in {"instructor", "researcher", "admin"}:
        raise PlatformError(
            "syntax",
            "Instructor, researcher, or admin role required to view cohort analytics.",
            status_code=403,
        )
    return storage.get_instructor_analytics()


# --- Research Evaluation & Experiments ---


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
    """Run all Section 11 Phase 3 research experiments."""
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
