import type { CircuitSchema } from './apiClient';

export type MasteryStatus = 'unseen' | 'novice' | 'developing' | 'proficient' | 'mastered';
export type ExperienceLevel = 'beginner' | 'intermediate' | 'advanced';
export type RecommendationCategory = 'remediate' | 'review' | 'advance' | 'challenge';
export type ActivityType = 'lesson' | 'challenge' | 'revision' | 'algorithm' | 'hint';
export type LessonStage = 'explanation' | 'math' | 'visualization' | 'circuit' | 'quiz' | 'practice';
export type DiagnosisStatus = 'passed' | 'confirmed_misconception' | 'insufficient_evidence';
export type ChallengeCategory =
  | 'conceptual'
  | 'mcq'
  | 'gate_exercise'
  | 'circuit_construction'
  | 'probability'
  | 'debugging'
  | 'algorithm'
  | 'optimization';

export interface TestCaseSummary {
  case_id: string;
  name: string;
  visibility: 'visible' | 'hidden';
  description: string;
}

export interface TestCaseResult {
  case_id: string;
  name: string;
  visibility: 'visible' | 'hidden';
  passed: boolean;
  detail: string;
}

export interface ConceptSpec {
  concept_id: string;
  name: string;
  description: string;
  level: number;
  prerequisites: string[];
  mastery_threshold: number;
}

export interface TaskSpecSummary {
  task_id: string;
  title: string;
  concept_id: string;
  secondary_concepts: string[];
  difficulty: number;
  difficulty_tier?: ExperienceLevel;
  task_type: 'circuit' | 'code' | 'assessment';
  category: ChallengeCategory;
  prompt: string;
  expected_behavior?: string;
  evaluation_criteria?: string[];
  visible_test_cases?: TestCaseSummary[];
  hidden_test_count?: number;
  max_score?: number;
  hint_count?: number;
  hints: string[];
  estimated_minutes: number;
  starter_circuit?: CircuitSchema | null;
  starter_code?: string | null;
  assessment_options: string[];
  source?: 'curated' | 'template_generated' | 'llm_generated';
  validated?: boolean;
}

export interface LessonFormula {
  title: string;
  expression: string;
  interpretation: string;
}

export interface LessonQuizQuestionPublic {
  question_id: string;
  prompt: string;
  options: string[];
}

export interface LessonSpecPublic {
  lesson_id: string;
  concept_id: string;
  title: string;
  difficulty_tier: ExperienceLevel;
  estimated_minutes: number;
  learning_objectives: string[];
  concept_explanation: string;
  mathematical_formulas: LessonFormula[];
  interactive_experiment_id: string;
  demo_circuit: CircuitSchema;
  demo_explanation: string;
  quiz_questions: LessonQuizQuestionPublic[];
  practice_task_id: string;
}

export interface LessonProgressState {
  lesson_id: string;
  concept_id: string;
  title: string;
  difficulty_tier: ExperienceLevel;
  completed_stages: LessonStage[];
  quiz_score: number | null;
  completed: boolean;
  updated_at: string | null;
}

export interface LessonListItem {
  lesson: LessonSpecPublic;
  progress: LessonProgressState | null;
}

export interface LessonProgressUpdateResponse {
  progress: LessonProgressState;
  quiz_feedback: Array<{
    question_id: string;
    passed: boolean;
    explanation: string;
  }>;
  mastery_delta: number;
}

export interface CurriculumResponse {
  concepts: ConceptSpec[];
  tasks: TaskSpecSummary[];
}

export interface MasteryRuleBreakdown {
  weighted_accuracy: number;
  decay_applied: number;
  streak_bonus_last: number;
  hint_penalty_last: number;
  last_effective_score: number;
  rules_triggered: string[];
}

export interface MasteryRuleTrace {
  concept_id: string;
  concept_weight: number;
  prior_mastery: number;
  days_since_last_practice: number;
  decay_delta: number;
  decayed_prior: number;
  raw_score: number;
  hint_penalty: number;
  effective_score: number;
  difficulty_factor: number;
  learning_rate: number;
  streak_bonus: number;
  struggle_penalty: number;
  new_mastery: number;
  new_confidence: number;
  status_before: MasteryStatus;
  status_after: MasteryStatus;
  rules_triggered: string[];
  explanation: string;
}

export interface ConceptMasteryState {
  concept_id: string;
  concept_name: string;
  level: number;
  prerequisites: string[];
  prerequisites_met: boolean;
  mastery_score: number;
  mastery_percent: number;
  status_label: string;
  status: MasteryStatus;
  confidence: number;
  bkt_mastery: number;
  attempt_count: number;
  success_count: number;
  consecutive_successes: number;
  consecutive_failures: number;
  last_practiced_at: string | null;
  updated_at: string;
  rule_breakdown: MasteryRuleBreakdown | null;
}

export interface LearnerSummary {
  learner_id: string;
  display_name: string;
  experience_level: ExperienceLevel;
  learning_goal: string | null;
  overall_mastery: number;
  overall_mastery_percent: number;
  mastered_concepts: number;
  total_concepts: number;
  total_attempts: number;
  completed_challenges: number;
  accuracy: number;
  created_at: string;
  updated_at: string;
}

export interface LearnerProfileResponse extends LearnerSummary {
  email: string | null;
  total_time_seconds: number;
  total_hints_used: number;
  concept_mastery: ConceptMasteryState[];
}

export interface AuthUserInfo {
  user_id: string;
  username: string;
  email: string | null;
  role: 'learner' | 'instructor' | 'researcher' | 'admin';
  learner_id: string;
  created_at: string;
  last_login_at: string | null;
}

export interface AuthResponse {
  access_token: string;
  token_type: 'bearer';
  expires_at: string;
  user: AuthUserInfo;
  profile: LearnerProfileResponse;
}

export interface MisconceptionDiagnosis {
  misconception_id: string | null;
  learner_id: string | null;
  attempt_id: string | null;
  task_id: string | null;
  concept_id: string;
  misconception_code: string;
  title: string;
  description: string;
  confidence: number;
  evidence: Record<string, unknown>;
  corrective_explanation: string;
  recommended_action: string;
  recommended_task_id: string | null;
  resolved: boolean;
  detected_at: string | null;
}

export interface EvaluationFeedback {
  passed: boolean;
  score: number;
  max_score?: number;
  earned_points?: number;
  submission_type: 'circuit' | 'code' | 'assessment';
  feedback: string;
  state_fidelity: number | null;
  measurement_tvd: number | null;
  circuit_metrics: Record<string, unknown> | null;
  checks: Array<{ name: string; passed: boolean; detail: string }>;
  test_results?: TestCaseResult[];
  compiled_circuit?: CircuitSchema | null;
  suggested_improvement?: string | null;
}

export interface AttemptRecord {
  attempt_id: string;
  learner_id: string;
  task_id: string;
  primary_concept_id: string;
  concept_ids: string[];
  submitted_at: string;
  passed: boolean;
  score: number;
  hints_used: number;
  duration_seconds: number;
  submission_type: 'circuit' | 'code' | 'assessment';
  evaluation: EvaluationFeedback;
  mastery_before: Record<string, number>;
  mastery_after: Record<string, number>;
  mastery_traces: MasteryRuleTrace[];
  diagnosis_status?: DiagnosisStatus;
  misconceptions: MisconceptionDiagnosis[];
}

export interface HintResponse {
  task_id: string;
  level: number;
  total_levels: number;
  hint_text: string;
  hints_used_total: number;
  score_penalty_percent: number;
  provider: string;
}

export interface SolutionResponse {
  task_id: string;
  unlocked: boolean;
  message: string;
  solution_circuit?: CircuitSchema | null;
  solution_code?: string | null;
  expected_probabilities?: Record<string, number> | null;
  explanation?: string | null;
}

export interface RecommendationScoreBreakdown {
  need_score: number;
  prereq_readiness: number;
  zpd_fit: number;
  novelty: number;
  decay_urgency: number;
  unlock_impact: number;
  misconception_boost: number;
  category_bonus: number;
}

export interface RecommendationItem {
  rank: number;
  activity_type?: ActivityType;
  task_id: string;
  lesson_id?: string | null;
  algorithm_id?: string | null;
  title: string;
  concept_id: string;
  concept_name: string;
  difficulty: number;
  recommended_difficulty_tier?: ExperienceLevel;
  task_type: 'circuit' | 'code' | 'assessment';
  category: RecommendationCategory;
  priority_score: number;
  score_breakdown: RecommendationScoreBreakdown;
  prerequisites_met: boolean;
  current_mastery: number;
  predicted_success_prob: number;
  target_misconception?: string | null;
  rationale: string;
}

export interface RecommendationResponse {
  recommendation_id: string;
  learner_id: string;
  generated_at: string;
  strategy: string;
  items: RecommendationItem[];
}

export interface AttemptSubmissionResponse {
  attempt: AttemptRecord;
  updated_mastery: ConceptMasteryState[];
  recommendations: RecommendationResponse;
  diagnosis_status?: DiagnosisStatus;
  detected_misconceptions: MisconceptionDiagnosis[];
}

export interface ChallengeValidationReport {
  valid: boolean;
  schema_valid: boolean;
  simulation_succeeded: boolean;
  reference_passed: boolean;
  starter_fails_as_expected: boolean | null;
  checks: Array<{ check_name: string; passed: boolean; detail: string }>;
}

export interface GeneratedChallengePublicRecord {
  challenge: TaskSpecSummary;
  validation: ChallengeValidationReport;
  created_for_learner_id: string | null;
  created_at: string;
}

export type GeneratedChallengeRecord = GeneratedChallengePublicRecord & {
  reference_circuit?: CircuitSchema | null;
  correct_option_index?: number | null;
  solution_explanation?: string;
};

export interface DifficultyPerformanceStat {
  difficulty: number;
  attempts: number;
  passed: number;
  accuracy: number;
  avg_duration_seconds: number;
}

export interface MasteryHistoryPoint {
  step: number;
  submitted_at: string;
  task_id: string;
  primary_concept_id: string;
  passed: boolean;
  overall_mastery_percent: number;
  primary_mastery_percent: number;
}

export interface AnalyticsDashboardResponse {
  learner_id: string;
  display_name: string;
  experience_level: ExperienceLevel;
  total_attempts: number;
  completed_challenges: number;
  completed_lessons?: number;
  total_lessons?: number;
  overall_accuracy: number;
  overall_mastery_percent: number;
  avg_duration_seconds: number;
  total_hints_used: number;
  strong_concepts: string[];
  weak_concepts: string[];
  concept_mastery: ConceptMasteryState[];
  lesson_progress?: LessonProgressState[];
  performance_by_difficulty: DifficultyPerformanceStat[];
  mastery_timeline: MasteryHistoryPoint[];
  active_misconceptions: MisconceptionDiagnosis[];
  recent_attempts: AttemptRecord[];
  recommendations: RecommendationItem[];
}

export interface CohortConceptStat {
  concept_id: string;
  concept_name: string;
  avg_mastery_percent: number;
  mastered_count: number;
  learner_count: number;
}

export interface CohortMisconceptionStat {
  misconception_code: string;
  title: string;
  occurrences: number;
  unresolved_count: number;
}

export interface InstructorAnalyticsResponse {
  total_learners: number;
  total_attempts: number;
  overall_pass_rate: number;
  avg_mastery_percent: number;
  concept_stats: CohortConceptStat[];
  common_misconceptions: CohortMisconceptionStat[];
  challenge_pass_rates: Array<{
    task_id: string;
    attempts: number;
    passed: number;
    pass_rate: number;
  }>;
}

export interface RepairVerificationCheck {
  check_name: string;
  passed: boolean;
  detail: string;
}

export interface RepairCircuitResponse {
  verified: boolean;
  status: 'repaired_and_verified' | 'already_valid' | 'no_verified_repair_found';
  mode_used: 'repair' | 'optimize';
  original_circuit: CircuitSchema;
  repaired_circuit?: CircuitSchema | null;
  original_code: string;
  repaired_code?: string | null;
  code_diff: string;
  rules_applied: string[];
  metrics_before: { depth?: number; gate_count?: number; total_gates?: number; qiskit_depth?: number; [key: string]: unknown };
  metrics_after?: { depth?: number; gate_count?: number; total_gates?: number; qiskit_depth?: number; [key: string]: unknown } | null;
  state_fidelity?: number | null;
  measurement_tvd?: number | null;
  explanation: string;
  verification_checks: RepairVerificationCheck[];
  provider: string;
}

export interface GateExplanationStep {
  step: number;
  gate: string;
  qubits: number[];
  params: number[];
  mathematical_operation: string;
  state_before_summary: string;
  state_after_summary: string;
  probabilities: Record<string, number>;
  bloch_vectors: Array<{ theta: number; phi: number; r: number; x?: number; y?: number; z?: number }>;
  purpose: string;
  contribution_to_output: string;
}

export interface ExplainCircuitResponse {
  num_qubits: number;
  gate_count: number;
  circuit_metrics: Record<string, unknown>;
  final_probabilities: Record<string, number>;
  final_statevector: number[][];
  steps: GateExplanationStep[];
  overall_summary: string;
  provider: string;
}

export interface TutorAskResponse {
  answer: string;
  provider: string;
  circuit_metrics: Record<string, unknown> | null;
  probabilities: Record<string, number> | null;
  step_by_step: GateExplanationStep[];
  detected_issues: string[];
  suggested_next_steps: string[];
}

export interface TutorProviderStatus {
  external_llm_configured: boolean;
  configured_model: string | null;
  default_provider: string;
  message: string;
}

export interface AlgorithmDemoSpec {
  algorithm_id: string;
  name: string;
  category: string;
  difficulty_tier: ExperienceLevel;
  num_qubits: number;
  description: string;
  purpose: string;
  mathematical_background: string;
  hardware_scope_note: string | null;
  circuit: CircuitSchema;
  source_code: string;
  expected_output: string;
  parameter_names: string[];
  default_params: number[];
  exercise_task_ids: string[];
}

export interface AlgorithmSimulationResponse {
  algorithm: AlgorithmDemoSpec;
  simulation: { probabilities?: Record<string, number>; ideal_probabilities?: Record<string, number>; counts?: Record<string, number>; [key: string]: unknown };
  step_explanations: GateExplanationStep[];
}

export interface ReplayEvaluationMetrics {
  learner_id: string;
  total_attempts: number;
  pass_rate: number;
  outcome_accuracy: number;
  brier_score: number;
  rmse: number;
  log_loss: number;
  roc_auc: number | null;
  bkt_accuracy: number;
  bkt_brier_score: number;
  mean_mastery_gain: number;
  final_overall_mastery: number;
  prereq_compliance_rate: number;
  determinism_verified: boolean;
}

export interface PolicyBenchmarkResult {
  policy_name: string;
  num_learners: number;
  total_interactions: number;
  pre_test_score?: number;
  post_test_score?: number;
  mean_final_mastery: number;
  mean_mastery_gain: number;
  mean_pass_rate: number;
  completion_rate?: number;
  avg_steps_to_mastery?: number | null;
  mastered_concepts_per_learner: number;
  prereq_violation_rate: number;
  outcome_accuracy: number;
  brier_score: number;
  log_loss: number;
  calibration_ece?: number;
  roc_auc: number | null;
}

export interface BenchmarkResponse {
  seed: number;
  rule_config: Record<string, unknown>;
  policies: PolicyBenchmarkResult[];
  summary: string;
}

export interface MisconceptionExperimentResult {
  total_cases: number;
  accuracy: number;
  macro_precision: number;
  macro_recall: number;
  macro_f1: number;
  per_class: Array<{
    misconception_code: string;
    support: number;
    precision: number;
    recall: number;
    f1: number;
  }>;
  confusion_matrix: Record<string, Record<string, number>>;
}

export interface ChallengeGenExperimentResult {
  total_generated: number;
  generation_success_rate: number;
  schema_validation_rate: number;
  simulation_success_rate: number;
  expected_behavior_pass_rate: number;
  difficulty_appropriateness_rate?: number;
  invalid_candidate_rejection_rate: number;
}

export interface MasteryComparisonResult {
  total_predictions: number;
  rule_based_accuracy: number;
  rule_based_brier: number;
  rule_based_log_loss: number;
  rule_based_ece: number;
  rule_based_auc: number | null;
  bkt_accuracy: number;
  bkt_brier: number;
  bkt_log_loss: number;
  bkt_ece: number;
  bkt_auc: number | null;
  summary: string;
}

export interface RecommendationExperimentResult {
  num_learners: number;
  seed: number;
  policies: Array<{
    policy_name: string;
    target_gap_hit_rate: number;
    prereq_compliance_rate: number;
    post_recommendation_mastery_gain: number;
    mean_targeted_mastery_after: number;
  }>;
  summary: string;
}

export interface Phase3ExperimentsResponse {
  seed: number;
  experiment_1_adaptive_effectiveness: BenchmarkResponse;
  experiment_2_misconception_detection: MisconceptionExperimentResult;
  experiment_3_challenge_validation: ChallengeGenExperimentResult;
  experiment_4_mastery_prediction: MasteryComparisonResult;
  experiment_5_recommendation_quality: RecommendationExperimentResult;
}

export const SESSION_STORAGE_KEYS = {
  token: 'qora_auth_token',
  learnerId: 'qora_active_learner',
  username: 'qora_auth_username',
  role: 'qora_user_role',
} as const;

export function saveAuthSession(auth: AuthResponse): void {
  if (typeof window === 'undefined') return;
  localStorage.setItem(SESSION_STORAGE_KEYS.token, auth.access_token);
  localStorage.setItem(SESSION_STORAGE_KEYS.learnerId, auth.user.learner_id);
  localStorage.setItem(SESSION_STORAGE_KEYS.username, auth.user.username);
  localStorage.setItem(SESSION_STORAGE_KEYS.role, auth.user.role || 'learner');
}

export function clearAuthSession(): void {
  if (typeof window === 'undefined') return;
  localStorage.removeItem(SESSION_STORAGE_KEYS.token);
  localStorage.removeItem(SESSION_STORAGE_KEYS.username);
  localStorage.removeItem(SESSION_STORAGE_KEYS.role);
}

export function getStoredToken(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(SESSION_STORAGE_KEYS.token);
}

export function getStoredRole(): AuthUserInfo['role'] | null {
  if (typeof window === 'undefined') return null;
  const r = localStorage.getItem(SESSION_STORAGE_KEYS.role);
  if (r === 'learner' || r === 'instructor' || r === 'researcher' || r === 'admin') {
    return r;
  }
  return null;
}

export function normalizeCircuitForBackend(circuit: CircuitSchema, taskId?: string): CircuitSchema {
  return {
    num_qubits: circuit.num_qubits,
    num_clbits: circuit.num_clbits,
    gates: (circuit.gates || []).map((g) => ({
      name: g.name.toLowerCase(),
      qubits: g.qubits,
      params: g.params ?? [],
      layer: g.layer ?? 0,
    })),
    measurements: (circuit.measurements || []).map((m) => ({
      qubit: m.qubit,
      clbit: m.clbit,
    })),
    metadata: {
      framework: circuit.metadata?.framework || 'qiskit',
      task_id: taskId ?? circuit.metadata?.task_id ?? null,
    },
  };
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getStoredToken();
  const res = await fetch(`/api/adaptive${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers || {}),
    },
  });
  if (res.status === 204) {
    return undefined as T;
  }
  const data = await res.json();
  if (!res.ok) {
    const msg = data?.error?.message || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return data as T;
}

export const AdaptiveAPI = {
  register: (payload: {
    username: string;
    display_name: string;
    email?: string;
    password: string;
    experience_level: ExperienceLevel;
    role?: 'learner' | 'instructor';
    invite_code?: string;
  }) =>
    requestJson<AuthResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  login: (payload: { username_or_email: string; password: string }) =>
    requestJson<AuthResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  logout: () => requestJson<void>('/auth/logout', { method: 'POST' }),

  me: () => requestJson<AuthUserInfo>('/auth/me'),

  getCurriculum: (learnerId?: string) =>
    requestJson<CurriculumResponse>(
      learnerId ? `/curriculum?learner_id=${encodeURIComponent(learnerId)}` : '/curriculum'
    ),

  getTask: (taskId: string) =>
    requestJson<TaskSpecSummary>(`/curriculum/tasks/${encodeURIComponent(taskId)}`),

  listLearners: () => requestJson<LearnerSummary[]>('/learners'),

  createLearner: (payload: {
    learner_id: string;
    display_name: string;
    experience_level: ExperienceLevel;
    learning_goal?: string;
  }) =>
    requestJson<LearnerProfileResponse>('/learners', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getLearner: (learnerId: string) =>
    requestJson<LearnerProfileResponse>(`/learners/${encodeURIComponent(learnerId)}`),

  getAttempts: (learnerId: string) =>
    requestJson<AttemptRecord[]>(`/learners/${encodeURIComponent(learnerId)}/attempts`),

  getMisconceptions: (learnerId: string, includeResolved = true) =>
    requestJson<MisconceptionDiagnosis[]>(
      `/learners/${encodeURIComponent(learnerId)}/misconceptions?include_resolved=${includeResolved}`
    ),

  getRecommendations: (learnerId: string, limit = 5, persist = false) =>
    requestJson<RecommendationResponse>(
      `/learners/${encodeURIComponent(learnerId)}/recommendations?limit=${limit}&persist=${persist}`
    ),

  getAnalytics: (learnerId: string) =>
    requestJson<AnalyticsDashboardResponse>(`/learners/${encodeURIComponent(learnerId)}/analytics`),

  generateChallenge: (payload: {
    learner_id?: string;
    concept_id?: string;
    difficulty?: number;
    category?: ChallengeCategory;
    use_llm?: boolean;
  }) =>
    requestJson<GeneratedChallengePublicRecord>('/learning/challenges/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listLessons: (learnerId?: string) =>
    requestJson<LessonListItem[]>(
      learnerId ? `/lessons?learner_id=${encodeURIComponent(learnerId)}` : '/lessons'
    ),

  getLesson: (lessonId: string, learnerId?: string) =>
    requestJson<LessonListItem>(
      `/lessons/${encodeURIComponent(lessonId)}${
        learnerId ? `?learner_id=${encodeURIComponent(learnerId)}` : ''
      }`
    ),

  updateLessonProgress: (
    lessonId: string,
    payload: {
      learner_id?: string;
      stage: LessonStage;
      quiz_answers?: Record<string, number>;
    }
  ) =>
    requestJson<LessonProgressUpdateResponse>(`/lessons/${encodeURIComponent(lessonId)}/progress`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  requestHint: (
    taskId: string,
    payload: {
      learner_id?: string;
      level: number;
      use_llm?: boolean;
    }
  ) =>
    requestJson<HintResponse>(`/learning/challenges/${encodeURIComponent(taskId)}/hint`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  revealSolution: (taskId: string, learnerId?: string) =>
    requestJson<SolutionResponse>(`/learning/challenges/${encodeURIComponent(taskId)}/solution`, {
      method: 'POST',
      body: JSON.stringify({ learner_id: learnerId ?? null }),
    }),

  getTutorProviderStatus: () => requestJson<TutorProviderStatus>('/tutor/status'),

  explainCircuit: (payload: {
    circuit?: CircuitSchema;
    code?: string;
    task_id?: string;
    lesson_id?: string;
    use_llm?: boolean;
  }) =>
    requestJson<ExplainCircuitResponse>('/tutor/explain-circuit', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  askTutor: (payload: {
    learner_id?: string;
    question: string;
    circuit?: CircuitSchema;
    code?: string;
    task_id?: string;
    lesson_id?: string;
    use_llm?: boolean;
  }) =>
    requestJson<TutorAskResponse>('/tutor/ask', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  repairCircuit: (payload: {
    learner_id?: string;
    circuit?: CircuitSchema;
    code?: string;
    task_id?: string;
    mode?: 'auto' | 'repair' | 'optimize';
    shots?: number;
    seed?: number;
    use_llm?: boolean;
  }) =>
    requestJson<RepairCircuitResponse>('/tutor/repair', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listAlgorithms: (query?: string, difficultyTier?: string) => {
    const params = new URLSearchParams();
    if (query) params.set('q', query);
    if (difficultyTier) params.set('difficulty_tier', difficultyTier);
    const qs = params.toString();
    return requestJson<AlgorithmDemoSpec[]>(`/algorithms${qs ? `?${qs}` : ''}`);
  },

  getAlgorithm: (algorithmId: string) =>
    requestJson<AlgorithmDemoSpec>(`/algorithms/${encodeURIComponent(algorithmId)}`),

  simulateAlgorithm: (
    algorithmId: string,
    payload: { params?: number[]; shots?: number; noise_rate?: number; seed?: number }
  ) =>
    requestJson<AlgorithmSimulationResponse>(
      `/algorithms/${encodeURIComponent(algorithmId)}/simulate`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  getInstructorAnalytics: () => requestJson<InstructorAnalyticsResponse>('/instructor/analytics'),

  submitAttempt: (
    learnerId: string,
    payload: {
      task_id: string;
      submission_type: 'circuit' | 'code' | 'assessment';
      circuit?: CircuitSchema;
      code?: string;
      selected_option?: number;
      hints_used: number;
      duration_seconds: number;
    }
  ) =>
    requestJson<AttemptSubmissionResponse>(
      `/learners/${encodeURIComponent(learnerId)}/attempts`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  evaluateReplay: (learnerId: string) =>
    requestJson<ReplayEvaluationMetrics>(`/learners/${encodeURIComponent(learnerId)}/evaluation`),

  runBaselineBenchmark: (payload: {
    num_learners: number;
    steps_per_learner: number;
    seed: number;
  }) =>
    requestJson<BenchmarkResponse>('/adaptive/baseline-benchmark', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  runAllExperiments: (payload: {
    num_learners: number;
    steps_per_learner: number;
    seed: number;
  }) =>
    requestJson<Phase3ExperimentsResponse>('/adaptive/experiments', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
