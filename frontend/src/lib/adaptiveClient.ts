import type { CircuitSchema } from './apiClient';

export type MasteryStatus = 'unseen' | 'novice' | 'developing' | 'proficient' | 'mastered';
export type ExperienceLevel = 'beginner' | 'intermediate' | 'advanced';
export type RecommendationCategory = 'remediate' | 'review' | 'advance' | 'challenge';
export type ChallengeCategory =
  | 'conceptual'
  | 'mcq'
  | 'gate_exercise'
  | 'circuit_construction'
  | 'probability'
  | 'debugging'
  | 'algorithm'
  | 'optimization';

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
  task_type: 'circuit' | 'code' | 'assessment';
  category: ChallengeCategory;
  prompt: string;
  hints: string[];
  estimated_minutes: number;
  starter_circuit?: CircuitSchema | null;
  starter_code?: string | null;
  assessment_options: string[];
  source?: 'curated' | 'template_generated' | 'llm_generated';
  validated?: boolean;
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
  role: 'learner' | 'researcher' | 'admin';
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
  evidence: Record<string, any>;
  corrective_explanation: string;
  recommended_action: string;
  recommended_task_id: string | null;
  resolved: boolean;
  detected_at: string | null;
}

export interface EvaluationFeedback {
  passed: boolean;
  score: number;
  submission_type: 'circuit' | 'code' | 'assessment';
  feedback: string;
  state_fidelity: number | null;
  measurement_tvd: number | null;
  circuit_metrics: Record<string, any> | null;
  checks: Array<{ name: string; passed: boolean; detail: string }>;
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
  misconceptions: MisconceptionDiagnosis[];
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
  task_id: string;
  title: string;
  concept_id: string;
  concept_name: string;
  difficulty: number;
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

export interface GeneratedChallengeRecord {
  challenge: TaskSpecSummary;
  reference_circuit: CircuitSchema | null;
  correct_option_index: number | null;
  solution_explanation: string;
  validation: ChallengeValidationReport;
  created_for_learner_id: string | null;
  created_at: string;
}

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
  overall_accuracy: number;
  overall_mastery_percent: number;
  avg_duration_seconds: number;
  total_hints_used: number;
  strong_concepts: string[];
  weak_concepts: string[];
  concept_mastery: ConceptMasteryState[];
  performance_by_difficulty: DifficultyPerformanceStat[];
  mastery_timeline: MasteryHistoryPoint[];
  active_misconceptions: MisconceptionDiagnosis[];
  recent_attempts: AttemptRecord[];
  recommendations: RecommendationItem[];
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
  mean_final_mastery: number;
  mean_mastery_gain: number;
  mean_pass_rate: number;
  mastered_concepts_per_learner: number;
  prereq_violation_rate: number;
  outcome_accuracy: number;
  brier_score: number;
  log_loss: number;
  roc_auc: number | null;
}

export interface BenchmarkResponse {
  seed: number;
  rule_config: Record<string, any>;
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
  invalid_candidate_rejection_rate: number;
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
  experiment_4_recommendation_quality: RecommendationExperimentResult;
}

export const SESSION_STORAGE_KEYS = {
  token: 'qora_auth_token',
  learnerId: 'qora_active_learner',
  username: 'qora_auth_username',
} as const;

export function saveAuthSession(auth: AuthResponse): void {
  if (typeof window === 'undefined') return;
  localStorage.setItem(SESSION_STORAGE_KEYS.token, auth.access_token);
  localStorage.setItem(SESSION_STORAGE_KEYS.learnerId, auth.user.learner_id);
  localStorage.setItem(SESSION_STORAGE_KEYS.username, auth.user.username);
}

export function clearAuthSession(): void {
  if (typeof window === 'undefined') return;
  localStorage.removeItem(SESSION_STORAGE_KEYS.token);
  localStorage.removeItem(SESSION_STORAGE_KEYS.username);
}

export function getStoredToken(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem(SESSION_STORAGE_KEYS.token);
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
    requestJson<GeneratedChallengeRecord>('/learning/challenges/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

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
