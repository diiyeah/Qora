"""Pydantic contracts for Phase 3 persistent learner data, auth, lessons, challenges, tutor, algorithms, and evaluation."""

from typing import Annotated, Any, Literal

from pydantic import Field

from .models import Circuit, ContractModel

MasteryStatus = Literal["unseen", "novice", "developing", "proficient", "mastered"]
ExperienceLevel = Literal["beginner", "intermediate", "advanced"]
RecommendationCategory = Literal["remediate", "review", "advance", "challenge"]
ActivityType = Literal["lesson", "challenge", "revision", "algorithm", "hint"]
LessonStage = Literal["explanation", "math", "visualization", "circuit", "quiz", "practice"]
DiagnosisStatus = Literal["passed", "confirmed_misconception", "insufficient_evidence"]
ChallengeCategory = Literal[
    "conceptual",
    "mcq",
    "gate_exercise",
    "circuit_construction",
    "probability",
    "debugging",
    "algorithm",
    "optimization",
]


class ConceptSpec(ContractModel):
    concept_id: str
    name: str
    description: str
    level: Annotated[int, Field(ge=1, le=4, strict=True)]
    prerequisites: list[str]
    mastery_threshold: float = 0.65


class TestCaseSummary(ContractModel):
    case_id: str
    name: str
    visibility: Literal["visible", "hidden"]
    description: str


class TestCaseResult(ContractModel):
    case_id: str
    name: str
    visibility: Literal["visible", "hidden"]
    passed: bool
    detail: str


class TaskSpecSummary(ContractModel):
    task_id: str
    title: str
    concept_id: str
    secondary_concepts: list[str] = Field(default_factory=list)
    difficulty: Annotated[int, Field(ge=1, le=4, strict=True)]
    difficulty_tier: ExperienceLevel = "beginner"
    task_type: Literal["circuit", "code", "assessment"]
    category: ChallengeCategory = "circuit_construction"
    prompt: str
    expected_behavior: str = ""
    evaluation_criteria: list[str] = Field(default_factory=list)
    visible_test_cases: list[TestCaseSummary] = Field(default_factory=list)
    hidden_test_count: int = 0
    max_score: float = 100.0
    hint_count: int = 3
    hints: list[str] = Field(default_factory=list)
    estimated_minutes: int = 5
    starter_circuit: Circuit | None = None
    starter_code: str | None = None
    assessment_options: list[str] = Field(default_factory=list)
    source: Literal["curated", "template_generated", "llm_generated"] = "curated"
    validated: bool = True


class CurriculumResponse(ContractModel):
    concepts: list[ConceptSpec]
    tasks: list[TaskSpecSummary]


# --- Lessons (Feature Group A1) ---


class LessonFormula(ContractModel):
    title: str
    expression: str
    interpretation: str


class LessonQuizQuestionPublic(ContractModel):
    question_id: str
    prompt: str
    options: list[str]


class LessonSpecPublic(ContractModel):
    lesson_id: str
    concept_id: str
    title: str
    difficulty_tier: ExperienceLevel
    estimated_minutes: int
    learning_objectives: list[str]
    concept_explanation: str
    mathematical_formulas: list[LessonFormula]
    interactive_experiment_id: str
    demo_circuit: Circuit
    demo_explanation: str
    quiz_questions: list[LessonQuizQuestionPublic]
    practice_task_id: str


class LessonProgressState(ContractModel):
    lesson_id: str
    concept_id: str
    title: str
    difficulty_tier: ExperienceLevel
    completed_stages: list[LessonStage] = Field(default_factory=list)
    quiz_score: float | None = None
    completed: bool = False
    updated_at: str | None = None


class LessonListItem(ContractModel):
    lesson: LessonSpecPublic
    progress: LessonProgressState | None = None


class LessonProgressUpdateRequest(ContractModel):
    learner_id: str | None = None
    stage: LessonStage
    quiz_answers: dict[str, int] | None = None


class LessonProgressUpdateResponse(ContractModel):
    progress: LessonProgressState
    quiz_feedback: list[dict[str, Any]] = Field(default_factory=list)
    mastery_delta: float = 0.0


# --- Mastery & Rule Engine (Feature Group E1-E2) ---


class MasteryRuleConfig(ContractModel):
    """Explicit, inspectable parameters for the Phase 3 rule-based mastery engine."""

    initial_mastery: float = 0.0
    alpha_pass: float = 0.42
    alpha_fail: float = 0.25
    secondary_concept_weight: float = 0.5
    difficulty_multipliers: dict[int, float] = Field(
        default_factory=lambda: {1: 0.95, 2: 1.0, 3: 1.10, 4: 1.25}
    )
    hint_penalty_per_hint: float = 0.08
    max_hint_penalty: float = 0.32
    streak_bonus_step: float = 0.035
    max_streak_bonus: float = 0.10
    consecutive_failure_penalty: float = 0.05
    fast_solve_threshold_seconds: float = 45.0
    slow_solve_threshold_seconds: float = 180.0
    fast_solve_bonus: float = 0.03
    slow_solve_penalty: float = 0.03
    decay_grace_days: float = 7.0
    decay_rate_per_day: float = 0.02
    decay_floor: float = 0.15
    novice_max: float = 0.40
    developing_max: float = 0.60
    proficient_max: float = 0.80
    min_attempts_for_mastery: int = 2
    prereq_mastery_threshold: float = 0.60
    review_interval_days: float = 7.0


class MasteryRuleBreakdown(ContractModel):
    weighted_accuracy: float
    decay_applied: float
    streak_bonus_last: float
    hint_penalty_last: float
    time_adjustment_last: float = 0.0
    last_effective_score: float
    rules_triggered: list[str]


class MasteryRuleTrace(ContractModel):
    concept_id: str
    concept_weight: float
    prior_mastery: float
    days_since_last_practice: float
    decay_delta: float
    decayed_prior: float
    raw_score: float
    hint_penalty: float
    time_adjustment: float = 0.0
    effective_score: float
    difficulty_factor: float
    learning_rate: float
    streak_bonus: float
    struggle_penalty: float
    new_mastery: float
    new_confidence: float
    status_before: MasteryStatus
    status_after: MasteryStatus
    rules_triggered: list[str]
    explanation: str


class ConceptMasteryState(ContractModel):
    concept_id: str
    concept_name: str
    level: int
    prerequisites: list[str]
    prerequisites_met: bool
    mastery_score: float
    mastery_percent: int = 0
    status_label: str = "Unseen"
    status: MasteryStatus
    confidence: float
    bkt_mastery: float = 0.15
    attempt_count: int
    success_count: int
    consecutive_successes: int
    consecutive_failures: int
    recommended_difficulty_tier: ExperienceLevel = "beginner"
    last_practiced_at: str | None = None
    updated_at: str
    rule_breakdown: MasteryRuleBreakdown | None = None


class CreateLearnerRequest(ContractModel):
    learner_id: Annotated[
        str,
        Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$"),
    ]
    display_name: Annotated[str, Field(min_length=1, max_length=100)]
    email: str | None = None
    experience_level: ExperienceLevel = "beginner"
    learning_goal: str | None = None


class LearnerSummary(ContractModel):
    learner_id: str
    display_name: str
    experience_level: ExperienceLevel
    learning_goal: str | None = None
    overall_mastery: float
    overall_mastery_percent: int = 0
    mastered_concepts: int
    total_concepts: int
    total_attempts: int
    completed_challenges: int = 0
    completed_lessons: int = 0
    accuracy: float = 0.0
    created_at: str
    updated_at: str


class LearnerProfileResponse(ContractModel):
    learner_id: str
    display_name: str
    email: str | None = None
    experience_level: ExperienceLevel
    learning_goal: str | None = None
    overall_mastery: float
    overall_mastery_percent: int = 0
    mastered_concepts: int
    total_concepts: int
    total_attempts: int
    completed_challenges: int = 0
    completed_lessons: int = 0
    accuracy: float = 0.0
    total_time_seconds: float = 0.0
    total_hints_used: int = 0
    created_at: str
    updated_at: str
    concept_mastery: list[ConceptMasteryState]


class RegisterRequest(ContractModel):
    username: Annotated[str, Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")]
    display_name: Annotated[str, Field(min_length=1, max_length=100)]
    email: str | None = None
    password: Annotated[str, Field(min_length=6, max_length=128)]
    experience_level: ExperienceLevel = "beginner"
    learning_goal: str | None = None
    role: Literal["learner", "instructor", "researcher"] = "learner"


class LoginRequest(ContractModel):
    username_or_email: Annotated[str, Field(min_length=1, max_length=128)]
    password: Annotated[str, Field(min_length=1, max_length=128)]


class AuthUserInfo(ContractModel):
    user_id: str
    username: str
    email: str | None = None
    role: Literal["learner", "instructor", "researcher", "admin"] = "learner"
    learner_id: str
    created_at: str
    last_login_at: str | None = None


class AuthResponse(ContractModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: str
    user: AuthUserInfo
    profile: LearnerProfileResponse


# --- Misconceptions, Attempts, Hints (Feature Groups B & D) ---


class MisconceptionDiagnosis(ContractModel):
    misconception_id: str | None = None
    learner_id: str | None = None
    attempt_id: str | None = None
    task_id: str | None = None
    concept_id: str
    misconception_code: str
    title: str
    description: str
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: dict[str, Any] = Field(default_factory=dict)
    corrective_explanation: str
    recommended_action: str
    recommended_task_id: str | None = None
    resolved: bool = False
    detected_at: str | None = None


class SubmitAttemptRequest(ContractModel):
    task_id: str
    submission_type: Literal["circuit", "code", "assessment"] | None = None
    circuit: Circuit | None = None
    code: str | None = None
    selected_option: Annotated[int, Field(ge=0, strict=True)] | None = None
    passed: bool | None = None
    score: Annotated[float, Field(ge=0.0, le=1.0)] | None = None
    hints_used: Annotated[int, Field(ge=0, le=20, strict=True)] = 0
    duration_seconds: Annotated[float, Field(ge=0.0)] = 0.0
    submitted_at: str | None = None


class EvaluationFeedback(ContractModel):
    passed: bool
    score: float
    max_score: float = 100.0
    earned_points: float = 0.0
    submission_type: Literal["circuit", "code", "assessment"]
    feedback: str
    state_fidelity: float | None = None
    measurement_tvd: float | None = None
    circuit_metrics: dict[str, Any] | None = None
    checks: list[dict[str, Any]] = Field(default_factory=list)
    test_results: list[TestCaseResult] = Field(default_factory=list)
    compiled_circuit: Circuit | None = None
    suggested_improvement: str | None = None


class AttemptRecord(ContractModel):
    attempt_id: str
    learner_id: str
    task_id: str
    primary_concept_id: str
    concept_ids: list[str]
    submitted_at: str
    passed: bool
    score: float
    hints_used: int
    duration_seconds: float
    submission_type: Literal["circuit", "code", "assessment"]
    evaluation: EvaluationFeedback
    mastery_before: dict[str, float]
    mastery_after: dict[str, float]
    mastery_traces: list[MasteryRuleTrace]
    diagnosis_status: DiagnosisStatus = "passed"
    misconceptions: list[MisconceptionDiagnosis] = Field(default_factory=list)


class HintRequest(ContractModel):
    learner_id: str | None = None
    level: Annotated[int, Field(ge=1, le=3, strict=True)] = 1
    use_llm: bool = False


class HintResponse(ContractModel):
    task_id: str
    level: int
    total_levels: int
    hint_text: str
    hints_used_total: int
    score_penalty_percent: int
    provider: str


class SolutionRequest(ContractModel):
    learner_id: str | None = None


class SolutionResponse(ContractModel):
    task_id: str
    unlocked: bool
    message: str
    solution_circuit: Circuit | None = None
    solution_code: str | None = None
    expected_probabilities: dict[str, float] | None = None
    explanation: str | None = None


class RecommendationScoreBreakdown(ContractModel):
    need_score: float
    prereq_readiness: float
    zpd_fit: float
    novelty: float
    decay_urgency: float
    unlock_impact: float
    misconception_boost: float = 0.0
    category_bonus: float


class RecommendationItem(ContractModel):
    rank: int
    activity_type: ActivityType = "challenge"
    task_id: str
    lesson_id: str | None = None
    algorithm_id: str | None = None
    title: str
    concept_id: str
    concept_name: str
    difficulty: int
    recommended_difficulty_tier: ExperienceLevel = "beginner"
    task_type: Literal["circuit", "code", "assessment"]
    category: RecommendationCategory
    priority_score: float
    score_breakdown: RecommendationScoreBreakdown
    prerequisites_met: bool
    current_mastery: float
    predicted_success_prob: float
    target_misconception: str | None = None
    rationale: str


class RecommendationResponse(ContractModel):
    recommendation_id: str
    learner_id: str
    generated_at: str
    strategy: str
    items: list[RecommendationItem]


class AttemptSubmissionResponse(ContractModel):
    attempt: AttemptRecord
    updated_mastery: list[ConceptMasteryState]
    recommendations: RecommendationResponse
    diagnosis_status: DiagnosisStatus = "passed"
    detected_misconceptions: list[MisconceptionDiagnosis] = Field(default_factory=list)


# --- Challenge Generation & Validation (Server-Side Secret Isolation) ---


class GenerateChallengeRequest(ContractModel):
    learner_id: str | None = None
    concept_id: str | None = None
    difficulty: Annotated[int, Field(ge=1, le=4, strict=True)] | None = None
    category: ChallengeCategory | None = None
    use_llm: bool = False
    seed: Annotated[int, Field(ge=0, le=2**32 - 1, strict=True)] | None = None


class ChallengeValidationCheck(ContractModel):
    check_name: str
    passed: bool
    detail: str


class ChallengeValidationReport(ContractModel):
    valid: bool
    schema_valid: bool
    simulation_succeeded: bool
    reference_passed: bool
    starter_fails_as_expected: bool | None = None
    checks: list[ChallengeValidationCheck] = Field(default_factory=list)


class GeneratedChallengePublicRecord(ContractModel):
    """Public challenge representation: hidden tests and reference solutions stay server-side."""

    challenge: TaskSpecSummary
    validation: ChallengeValidationReport
    created_for_learner_id: str | None = None
    created_at: str


class GeneratedChallengeRecord(ContractModel):
    """Internal server-side record including reference solution for storage and tests."""

    challenge: TaskSpecSummary
    reference_circuit: Circuit | None = None
    correct_option_index: int | None = None
    solution_explanation: str
    validation: ChallengeValidationReport
    created_for_learner_id: str | None = None
    created_at: str


class ValidateChallengeRequest(ContractModel):
    title: str
    concept_id: str
    difficulty: Annotated[int, Field(ge=1, le=4, strict=True)] = 2
    category: ChallengeCategory = "circuit_construction"
    task_type: Literal["circuit", "assessment"] = "circuit"
    prompt: str
    hints: list[str] = Field(default_factory=list)
    starter_circuit: Circuit | None = None
    reference_circuit: Circuit | None = None
    target_state_wire: dict[str, list[float]] | None = None
    target_probs_wire: dict[str, float] | None = None
    required_gates: list[str] = Field(default_factory=list)
    forbidden_gates: list[str] = Field(default_factory=list)
    max_gates: int | None = None
    max_cnots: int | None = None
    max_depth: int | None = None
    assessment_options: list[str] = Field(default_factory=list)
    correct_option_index: int | None = None


# --- Deterministic AI Quantum Tutor (Feature Group C) ---


class GateExplanationStep(ContractModel):
    step: int
    gate: str
    qubits: list[int]
    params: list[float] = Field(default_factory=list)
    mathematical_operation: str
    state_before_summary: str
    state_after_summary: str
    probabilities: dict[str, float]
    bloch_vectors: list[dict[str, float]] = Field(default_factory=list)
    purpose: str
    contribution_to_output: str


class ExplainCircuitRequest(ContractModel):
    circuit: Circuit | None = None
    code: str | None = None
    task_id: str | None = None
    lesson_id: str | None = None
    use_llm: bool = False


class ExplainCircuitResponse(ContractModel):
    num_qubits: int
    gate_count: int
    circuit_metrics: dict[str, Any]
    final_probabilities: dict[str, float]
    final_statevector: list[list[float]]
    steps: list[GateExplanationStep]
    overall_summary: str
    provider: str


class TutorAskRequest(ContractModel):
    learner_id: str | None = None
    question: Annotated[str, Field(min_length=1, max_length=2000)]
    circuit: Circuit | None = None
    code: str | None = None
    task_id: str | None = None
    lesson_id: str | None = None
    use_llm: bool = False


class TutorAskResponse(ContractModel):
    answer: str
    provider: str
    circuit_metrics: dict[str, Any] | None = None
    probabilities: dict[str, float] | None = None
    step_by_step: list[GateExplanationStep] = Field(default_factory=list)
    detected_issues: list[str] = Field(default_factory=list)
    suggested_next_steps: list[str] = Field(default_factory=list)


# --- Quantum Algorithm Library (Feature Group F) ---


class AlgorithmDemoSpec(ContractModel):
    algorithm_id: str
    name: str
    category: str
    difficulty_tier: ExperienceLevel
    num_qubits: int
    description: str
    purpose: str
    mathematical_background: str
    hardware_scope_note: str | None = None
    circuit: Circuit
    source_code: str
    expected_output: str
    parameter_names: list[str] = Field(default_factory=list)
    default_params: list[float] = Field(default_factory=list)
    exercise_task_ids: list[str] = Field(default_factory=list)


class AlgorithmSimulateRequest(ContractModel):
    params: list[float] = Field(default_factory=list)
    shots: Annotated[int, Field(ge=1, le=20000, strict=True)] = 1024
    noise_rate: Annotated[float, Field(ge=0.0, le=0.5)] = 0.0
    seed: Annotated[int, Field(ge=0, le=2**32 - 1, strict=True)] = 42


class AlgorithmSimulationResponse(ContractModel):
    algorithm: AlgorithmDemoSpec
    simulation: dict[str, Any]
    step_explanations: list[GateExplanationStep]


# --- Analytics & Research Evaluation (Feature Groups G & J) ---


class DifficultyPerformanceStat(ContractModel):
    difficulty: int
    attempts: int
    passed: int
    accuracy: float
    avg_duration_seconds: float


class MasteryHistoryPoint(ContractModel):
    step: int
    submitted_at: str
    task_id: str
    primary_concept_id: str
    passed: bool
    overall_mastery_percent: int
    primary_mastery_percent: int


class AnalyticsDashboardResponse(ContractModel):
    learner_id: str
    display_name: str
    experience_level: ExperienceLevel
    total_attempts: int
    completed_challenges: int
    completed_lessons: int = 0
    total_lessons: int = 9
    overall_accuracy: float
    overall_mastery_percent: int
    avg_duration_seconds: float
    total_hints_used: int
    strong_concepts: list[str]
    weak_concepts: list[str]
    concept_mastery: list[ConceptMasteryState]
    lesson_progress: list[LessonProgressState] = Field(default_factory=list)
    performance_by_difficulty: list[DifficultyPerformanceStat]
    mastery_timeline: list[MasteryHistoryPoint]
    active_misconceptions: list[MisconceptionDiagnosis]
    recent_attempts: list[AttemptRecord]
    recommendations: list[RecommendationItem]


class CohortConceptStat(ContractModel):
    concept_id: str
    concept_name: str
    avg_mastery_percent: float
    mastered_count: int
    learner_count: int


class CohortMisconceptionStat(ContractModel):
    misconception_code: str
    title: str
    occurrences: int
    unresolved_count: int


class InstructorAnalyticsResponse(ContractModel):
    total_learners: int
    total_attempts: int
    overall_pass_rate: float
    avg_mastery_percent: float
    concept_stats: list[CohortConceptStat]
    common_misconceptions: list[CohortMisconceptionStat]
    challenge_pass_rates: list[dict[str, Any]]


class ReplayEvaluationMetrics(ContractModel):
    learner_id: str
    total_attempts: int
    pass_rate: float
    outcome_accuracy: float
    brier_score: float
    rmse: float
    log_loss: float
    roc_auc: float | None = None
    bkt_accuracy: float = 0.0
    bkt_brier_score: float = 0.0
    mean_mastery_gain: float
    final_overall_mastery: float
    prereq_compliance_rate: float
    determinism_verified: bool


class BenchmarkRequest(ContractModel):
    num_learners: Annotated[int, Field(ge=5, le=200, strict=True)] = 30
    steps_per_learner: Annotated[int, Field(ge=5, le=50, strict=True)] = 24
    seed: Annotated[int, Field(ge=0, le=2**32 - 1, strict=True)] = 42


class PolicyBenchmarkResult(ContractModel):
    policy_name: str
    num_learners: int
    total_interactions: int
    pre_test_score: float = 0.0
    post_test_score: float = 0.0
    mean_final_mastery: float
    mean_mastery_gain: float
    mean_pass_rate: float
    completion_rate: float = 0.0
    avg_steps_to_mastery: float | None = None
    mastered_concepts_per_learner: float
    prereq_violation_rate: float
    outcome_accuracy: float
    brier_score: float
    log_loss: float
    calibration_ece: float = 0.0
    roc_auc: float | None = None


class BenchmarkResponse(ContractModel):
    seed: int
    rule_config: MasteryRuleConfig
    policies: list[PolicyBenchmarkResult]
    summary: str


class MisconceptionEvalClassMetric(ContractModel):
    misconception_code: str
    support: int
    precision: float
    recall: float
    f1: float


class MisconceptionExperimentResult(ContractModel):
    total_cases: int
    accuracy: float
    macro_precision: float
    macro_recall: float
    macro_f1: float
    per_class: list[MisconceptionEvalClassMetric]
    confusion_matrix: dict[str, dict[str, int]]


class ChallengeGenExperimentResult(ContractModel):
    total_generated: int
    generation_success_rate: float
    schema_validation_rate: float
    simulation_success_rate: float
    expected_behavior_pass_rate: float
    difficulty_appropriateness_rate: float = 1.0
    invalid_candidate_rejection_rate: float


class RecommendationExperimentPolicy(ContractModel):
    policy_name: str
    target_gap_hit_rate: float
    prereq_compliance_rate: float
    post_recommendation_mastery_gain: float
    mean_targeted_mastery_after: float


class RecommendationExperimentResult(ContractModel):
    num_learners: int
    seed: int
    policies: list[RecommendationExperimentPolicy]
    summary: str


class MasteryComparisonResult(ContractModel):
    total_predictions: int
    rule_based_accuracy: float
    rule_based_brier: float
    rule_based_log_loss: float
    rule_based_ece: float
    rule_based_auc: float | None = None
    bkt_accuracy: float
    bkt_brier: float
    bkt_log_loss: float
    bkt_ece: float
    bkt_auc: float | None = None
    summary: str


class Phase3ExperimentsResponse(ContractModel):
    seed: int
    experiment_1_adaptive_effectiveness: BenchmarkResponse
    experiment_2_misconception_detection: MisconceptionExperimentResult
    experiment_3_challenge_validation: ChallengeGenExperimentResult
    experiment_4_mastery_prediction: MasteryComparisonResult
    experiment_5_recommendation_quality: RecommendationExperimentResult


class WorkspaceCreateRequest(ContractModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    learner_id: str | None = None
    circuit_schema: dict[str, Any] = Field(default_factory=dict)
    code: str = ""
    selected_backend: str = "aer"


class WorkspaceRecord(ContractModel):
    id: str
    name: str
    learner_id: str | None = None
    circuit_schema: dict[str, Any]
    code: str
    selected_backend: str
    created_at: str
