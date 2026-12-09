'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { CodeEditor } from '@/components/CodeEditor';
import {
  InstructorCohortAnalytics,
  LearningAnalytics,
} from '@/components/LearningAnalytics';
import { LessonPlayer } from '@/components/LessonPlayer';
import { QuantumVisualLab } from '@/components/QuantumVisualLab';
import { AlgorithmPlayground } from '@/components/AlgorithmPlayground';
import { QuantumTutorPanel } from '@/components/QuantumTutorPanel';
import { CircuitBuilder } from '@/components/circuit/CircuitBuilder';
import type { CircuitSchema } from '@/lib/apiClient';
import {
  AdaptiveAPI,
  AnalyticsDashboardResponse,
  AttemptRecord,
  AttemptSubmissionResponse,
  ChallengeCategory,
  clearAuthSession,
  ConceptMasteryState,
  CurriculumResponse,
  ExperienceLevel,
  GeneratedChallengeRecord,
  getStoredRole,
  getStoredToken,
  HintResponse,
  InstructorAnalyticsResponse,
  LearnerProfileResponse,
  LearnerSummary,
  MasteryStatus,
  normalizeCircuitForBackend,
  Phase3ExperimentsResponse,
  RecommendationItem,
  RecommendationResponse,
  ReplayEvaluationMetrics,
  SESSION_STORAGE_KEYS,
  SolutionResponse,
  TaskSpecSummary,
} from '@/lib/adaptiveClient';

const STATUS_BADGE: Record<MasteryStatus, string> = {
  unseen: 'bg-borders text-muted',
  novice: 'bg-error/20 text-error border border-error/40',
  developing: 'bg-warning/20 text-warning border border-warning/40',
  proficient: 'bg-blue-500/20 text-blue-300 border border-blue-500/40',
  mastered: 'bg-success/20 text-success border border-success/40',
};

const CATEGORY_BADGE: Record<string, string> = {
  remediate: 'bg-error/20 text-error border border-error/40',
  review: 'bg-warning/20 text-warning border border-warning/40',
  advance: 'bg-primary/20 text-primary border border-primary/40',
  challenge: 'bg-blue-500/20 text-blue-300 border border-blue-500/40',
};

const EMPTY_CIRCUIT: CircuitSchema = {
  num_qubits: 1,
  num_clbits: 1,
  gates: [],
  measurements: [{ qubit: 0, clbit: 0 }],
  metadata: { framework: 'qiskit', task_id: null },
};

export default function LearningMode() {
  const [curriculum, setCurriculum] = useState<CurriculumResponse | null>(null);
  const [learners, setLearners] = useState<LearnerSummary[]>([]);
  const [activeLearnerId, setActiveLearnerId] = useState<string>('');
  const [authUsername, setAuthUsername] = useState<string | null>(null);
  const [userRole, setUserRole] = useState<'learner' | 'instructor' | 'researcher' | 'admin' | null>(
    null
  );
  const [workspaceMode, setWorkspaceMode] = useState<
    'challenges' | 'lessons' | 'visualizations' | 'algorithms' | 'tutor'
  >('challenges');
  const [focusedLessonId, setFocusedLessonId] = useState<string | undefined>(undefined);
  const [profile, setProfile] = useState<LearnerProfileResponse | null>(null);
  const [recommendations, setRecommendations] = useState<RecommendationResponse | null>(null);
  const [attempts, setAttempts] = useState<AttemptRecord[]>([]);
  const [analytics, setAnalytics] = useState<AnalyticsDashboardResponse | null>(null);
  const [cohortAnalytics, setCohortAnalytics] = useState<InstructorAnalyticsResponse | null>(null);
  const [replayMetrics, setReplayMetrics] = useState<ReplayEvaluationMetrics | null>(null);
  const [experiments, setExperiments] = useState<Phase3ExperimentsResponse | null>(null);

  const [selectedTaskId, setSelectedTaskId] = useState<string>('');
  const [submissionMode, setSubmissionMode] = useState<'circuit' | 'code'>('circuit');
  const [circuitDraft, setCircuitDraft] = useState<CircuitSchema>(EMPTY_CIRCUIT);
  const [codeDraft, setCodeDraft] = useState<string>('circuit = QuantumCircuit(1, 1)\n');
  const [selectedOption, setSelectedOption] = useState<number | null>(null);
  const [revealedHints, setRevealedHints] = useState<number>(0);
  const [hintResponses, setHintResponses] = useState<HintResponse[]>([]);
  const [solutionResponse, setSolutionResponse] = useState<SolutionResponse | null>(null);
  const [isRequestingHint, setIsRequestingHint] = useState(false);
  const [isRevealingSolution, setIsRevealingSolution] = useState(false);
  const [taskStartedAt, setTaskStartedAt] = useState<number>(Date.now());
  const [lastSubmission, setLastSubmission] = useState<AttemptSubmissionResponse | null>(null);

  const [genConceptId, setGenConceptId] = useState<string>('');
  const [genCategory, setGenCategory] = useState<ChallengeCategory>('circuit_construction');
  const [generatedPreview, setGeneratedPreview] = useState<GeneratedChallengeRecord | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);

  const [rightTab, setRightTab] = useState<
    'analytics' | 'mastery' | 'history' | 'baseline' | 'cohort'
  >('analytics');
  const [expandedRecId, setExpandedRecId] = useState<string | null>(null);
  const [expandedConceptId, setExpandedConceptId] = useState<string | null>(null);

  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newLearnerId, setNewLearnerId] = useState('');
  const [newDisplayName, setNewDisplayName] = useState('');
  const [newExperience, setNewExperience] = useState<ExperienceLevel>('beginner');

  const [isLoading, setIsLoading] = useState(true);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isBenchmarking, setIsBenchmarking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const tasksById = useMemo(() => {
    const map: Record<string, TaskSpecSummary> = {};
    for (const t of curriculum?.tasks || []) {
      map[t.task_id] = t;
    }
    return map;
  }, [curriculum]);

  const activeTask = selectedTaskId ? tasksById[selectedTaskId] ?? null : null;

  const selectTask = useCallback((task: TaskSpecSummary) => {
    setSelectedTaskId(task.task_id);
    setCircuitDraft(
      task.starter_circuit
        ? JSON.parse(JSON.stringify(task.starter_circuit))
        : { ...EMPTY_CIRCUIT }
    );
    setCodeDraft(
      task.starter_code ||
        `circuit = QuantumCircuit(${task.starter_circuit?.num_qubits || 1}, ${
          task.starter_circuit?.num_clbits || 1
        })\n`
    );
    setSubmissionMode(task.task_type === 'code' ? 'code' : 'circuit');
    setSelectedOption(null);
    setRevealedHints(0);
    setHintResponses([]);
    setSolutionResponse(null);
    setTaskStartedAt(Date.now());
    setLastSubmission(null);
    setError(null);
  }, []);

  const loadLearnerData = useCallback(
    async (learnerId: string, currOverride?: CurriculumResponse | null) => {
      const [curr, prof, recs, atts, dash, evalMetrics] = await Promise.all([
        currOverride ? Promise.resolve(currOverride) : AdaptiveAPI.getCurriculum(learnerId),
        AdaptiveAPI.getLearner(learnerId),
        AdaptiveAPI.getRecommendations(learnerId, 5, false),
        AdaptiveAPI.getAttempts(learnerId),
        AdaptiveAPI.getAnalytics(learnerId),
        AdaptiveAPI.evaluateReplay(learnerId),
      ]);
      setCurriculum(curr);
      setProfile(prof);
      setRecommendations(recs);
      setAttempts(atts);
      setAnalytics(dash);
      setReplayMetrics(evalMetrics);
      if (typeof window !== 'undefined') {
        localStorage.setItem(SESSION_STORAGE_KEYS.learnerId, learnerId);
      }

      if (recs.items.length > 0) {
        const topTask = curr.tasks.find((t) => t.task_id === recs.items[0].task_id);
        if (topTask) {
          selectTask(topTask);
        }
      } else if (curr.tasks.length > 0 && !selectedTaskId) {
        selectTask(curr.tasks[0]);
      }
    },
    [selectTask, selectedTaskId]
  );

  useEffect(() => {
    let mounted = true;
    async function init() {
      setIsLoading(true);
      setError(null);
      try {
        const storedToken = getStoredToken();
        const storedRole = getStoredRole();
        const storedLearnerId =
          typeof window !== 'undefined'
            ? localStorage.getItem(SESSION_STORAGE_KEYS.learnerId)
            : null;
        if (mounted && storedRole) {
          setUserRole(storedRole);
        }
        if (storedToken) {
          try {
            const me = await AdaptiveAPI.me();
            if (mounted) {
              setAuthUsername(me.username);
              setUserRole(me.role);
            }
            if (me.role === 'instructor' || me.role === 'researcher' || me.role === 'admin') {
              const cohort = await AdaptiveAPI.getInstructorAnalytics();
              if (mounted) {
                setCohortAnalytics(cohort);
              }
            }
          } catch {
            clearAuthSession();
          }
        }

        let existingLearners = await AdaptiveAPI.listLearners();
        if (existingLearners.length === 0) {
          await AdaptiveAPI.createLearner({
            learner_id: 'demo-learner',
            display_name: 'Demo Quantum Learner',
            experience_level: 'beginner',
            learning_goal: 'Quantum gates, entanglement, and algorithms',
          });
          existingLearners = await AdaptiveAPI.listLearners();
        }
        if (!mounted) return;
        setLearners(existingLearners);

        const targetId =
          storedLearnerId && existingLearners.some((l) => l.learner_id === storedLearnerId)
            ? storedLearnerId
            : existingLearners[0].learner_id;

        const curr = await AdaptiveAPI.getCurriculum(targetId);
        if (!mounted) return;
        setActiveLearnerId(targetId);
        await loadLearnerData(targetId, curr);
      } catch (err: unknown) {
        if (mounted) {
          setError(err instanceof Error ? err.message : 'Failed to load adaptive learning backend.');
        }
      } finally {
        if (mounted) setIsLoading(false);
      }
    }
    init();
    return () => {
      mounted = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSelectLearner = async (learnerId: string) => {
    setActiveLearnerId(learnerId);
    setError(null);
    setIsLoading(true);
    try {
      await loadLearnerData(learnerId);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to switch learner.');
    } finally {
      setIsLoading(false);
    }
  };

  const handleCreateLearner = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newLearnerId.trim() || !newDisplayName.trim()) return;
    setError(null);
    setIsLoading(true);
    try {
      const created = await AdaptiveAPI.createLearner({
        learner_id: newLearnerId.trim(),
        display_name: newDisplayName.trim(),
        experience_level: newExperience,
      });
      const updatedList = await AdaptiveAPI.listLearners();
      setLearners(updatedList);
      setActiveLearnerId(created.learner_id);
      setShowCreateForm(false);
      setNewLearnerId('');
      setNewDisplayName('');
      await loadLearnerData(created.learner_id);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to create learner profile.');
    } finally {
      setIsLoading(false);
    }
  };

  const handleLogout = async () => {
    try {
      await AdaptiveAPI.logout();
    } catch {
      // ignore if already expired
    }
    clearAuthSession();
    setAuthUsername(null);
    setUserRole(null);
    setCohortAnalytics(null);
  };

  const handleRequestHint = async () => {
    if (!activeTask) return;
    const maxHints = activeTask.hint_count ?? 3;
    const nextLevel = Math.min(maxHints, hintResponses.length + 1);
    setIsRequestingHint(true);
    setError(null);
    try {
      const hintRes = await AdaptiveAPI.requestHint(activeTask.task_id, {
        learner_id: activeLearnerId || undefined,
        level: nextLevel,
        use_llm: false,
      });
      setHintResponses((prev) => {
        if (prev.some((h) => h.level === hintRes.level)) return prev;
        return [...prev, hintRes];
      });
      setRevealedHints(hintRes.hints_used_total);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to fetch progressive hint.');
    } finally {
      setIsRequestingHint(false);
    }
  };

  const handleRevealSolution = async () => {
    if (!activeTask) return;
    setIsRevealingSolution(true);
    setError(null);
    try {
      const solRes = await AdaptiveAPI.revealSolution(
        activeTask.task_id,
        activeLearnerId || undefined
      );
      setSolutionResponse(solRes);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to check solution availability.');
    } finally {
      setIsRevealingSolution(false);
    }
  };

  const handleGenerateChallenge = async () => {
    if (!activeLearnerId) return;
    setIsGenerating(true);
    setError(null);
    try {
      const record = await AdaptiveAPI.generateChallenge({
        learner_id: activeLearnerId,
        concept_id: genConceptId || undefined,
        category: genCategory,
        use_llm: false,
      });
      setGeneratedPreview(record);
      const updatedCurr = await AdaptiveAPI.getCurriculum(activeLearnerId);
      setCurriculum(updatedCurr);
      selectTask(record.challenge);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to generate validated challenge.');
    } finally {
      setIsGenerating(false);
    }
  };

  const handleSubmitAttempt = async () => {
    if (!activeLearnerId || !activeTask) return;
    if (activeTask.task_type === 'assessment' && selectedOption === null) {
      setError('Please select an answer option before submitting.');
      return;
    }

    setIsSubmitting(true);
    setError(null);
    const durationSeconds = Math.max(1, Math.round((Date.now() - taskStartedAt) / 1000));
    try {
      const isAssessment = activeTask.task_type === 'assessment';
      const subType: 'circuit' | 'code' | 'assessment' = isAssessment
        ? 'assessment'
        : submissionMode;

      const result = await AdaptiveAPI.submitAttempt(activeLearnerId, {
        task_id: activeTask.task_id,
        submission_type: subType,
        circuit:
          subType === 'circuit'
            ? normalizeCircuitForBackend(circuitDraft, activeTask.task_id)
            : undefined,
        code: subType === 'code' ? codeDraft : undefined,
        selected_option: isAssessment ? selectedOption ?? undefined : undefined,
        hints_used: revealedHints,
        duration_seconds: durationSeconds,
      });
      setLastSubmission(result);
      setRecommendations(result.recommendations);
      const [
        refreshedProfile,
        refreshedAttempts,
        refreshedDash,
        refreshedEval,
        refreshedList,
      ] = await Promise.all([
        AdaptiveAPI.getLearner(activeLearnerId),
        AdaptiveAPI.getAttempts(activeLearnerId),
        AdaptiveAPI.getAnalytics(activeLearnerId),
        AdaptiveAPI.evaluateReplay(activeLearnerId),
        AdaptiveAPI.listLearners(),
      ]);
      setProfile(refreshedProfile);
      setAttempts(refreshedAttempts);
      setAnalytics(refreshedDash);
      setReplayMetrics(refreshedEval);
      setLearners(refreshedList);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to submit attempt.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRunExperiments = async () => {
    setIsBenchmarking(true);
    setError(null);
    try {
      const res = await AdaptiveAPI.runAllExperiments({
        num_learners: 24,
        steps_per_learner: 24,
        seed: 42,
      });
      setExperiments(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to run Phase 3 experiments.');
    } finally {
      setIsBenchmarking(false);
    }
  };

  return (
    <div className="min-h-screen bg-background text-textMain flex flex-col font-sans">
      {/* Top Navigation */}
      <header className="h-14 border-b border-borders bg-panels flex items-center justify-between px-4 shrink-0">
        <div className="flex items-center gap-6">
          <Link href="/" className="text-lg font-bold text-primary tracking-wide">
            QORA
          </Link>
          <div className="flex gap-2">
            <Link
              href={
                activeTask
                  ? `/development?taskId=${encodeURIComponent(activeTask.task_id)}`
                  : '/development'
              }
              className="text-sm px-3 py-1 hover:bg-borders rounded text-muted transition-colors"
            >
              Development Lab
            </Link>
            <span className="text-sm px-3 py-1 bg-borders rounded text-textMain font-medium">
              Adaptive Learning
            </span>
          </div>
        </div>

        <div className="flex items-center gap-3">
          {authUsername ? (
            <div className="flex items-center gap-2 text-xs">
              <span className="px-2 py-0.5 rounded bg-success/20 text-success font-mono">
                @{authUsername}
              </span>
              <button onClick={handleLogout} className="text-muted hover:text-textMain underline">
                Sign out
              </button>
            </div>
          ) : (
            <Link href="/auth/login" className="text-xs text-primary hover:underline">
              Sign in
            </Link>
          )}

          <select
            aria-label="Select Learner"
            value={activeLearnerId}
            onChange={(e) => handleSelectLearner(e.target.value)}
            className="bg-background text-sm border border-borders rounded px-2.5 py-1 outline-none focus:border-primary"
          >
            {learners.map((l) => (
              <option key={l.learner_id} value={l.learner_id}>
                {l.display_name} ({l.overall_mastery_percent}%)
              </option>
            ))}
          </select>

          <button
            onClick={() => setShowCreateForm((prev) => !prev)}
            className="btn-secondary text-xs py-1.5 px-3"
          >
            {showCreateForm ? 'Close' : '+ Learner'}
          </button>
        </div>
      </header>

      {/* New Learner Bar */}
      {showCreateForm && (
        <form
          onSubmit={handleCreateLearner}
          className="border-b border-borders bg-panels/80 px-6 py-3 flex flex-wrap items-end gap-4"
        >
          <div>
            <label className="block text-xs text-muted mb-1">Learner ID</label>
            <input
              type="text"
              required
              pattern="^[a-zA-Z0-9][a-zA-Z0-9_-]*$"
              value={newLearnerId}
              onChange={(e) => setNewLearnerId(e.target.value)}
              placeholder="alice-01"
              className="bg-background border border-borders rounded px-2.5 py-1 text-sm outline-none focus:border-primary"
            />
          </div>
          <div>
            <label className="block text-xs text-muted mb-1">Display Name</label>
            <input
              type="text"
              required
              value={newDisplayName}
              onChange={(e) => setNewDisplayName(e.target.value)}
              placeholder="Alice Quantum"
              className="bg-background border border-borders rounded px-2.5 py-1 text-sm outline-none focus:border-primary"
            />
          </div>
          <div>
            <label className="block text-xs text-muted mb-1">Experience</label>
            <select
              value={newExperience}
              onChange={(e) => setNewExperience(e.target.value as ExperienceLevel)}
              className="bg-background border border-borders rounded px-2.5 py-1 text-sm outline-none focus:border-primary"
            >
              <option value="beginner">Beginner</option>
              <option value="intermediate">Intermediate</option>
              <option value="advanced">Advanced</option>
            </select>
          </div>
          <button type="submit" className="btn-primary text-xs py-1.5 px-4">
            Create Persistent Profile
          </button>
        </form>
      )}

      {error && (
        <div className="bg-error/15 border-b border-error/40 text-error px-6 py-2.5 text-sm flex items-center justify-between">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="text-xs underline ml-4">
            Dismiss
          </button>
        </div>
      )}

      {/* Phase 3 Multi-Modal Learning Mode Bar */}
      <nav className="border-b border-borders bg-panels/60 px-4 py-2 flex flex-wrap gap-2 items-center justify-between">
        <div className="flex flex-wrap gap-2">
          {(
            [
              ['challenges', 'Adaptive Challenges'],
              ['lessons', 'Structured Lessons (9)'],
              ['visualizations', 'Interactive Visual Lab'],
              ['algorithms', 'Algorithm Library (8)'],
              ['tutor', 'AI Quantum Tutor'],
            ] as const
          ).map(([modeKey, modeLabel]) => (
            <button
              key={modeKey}
              type="button"
              onClick={() => setWorkspaceMode(modeKey)}
              className={`px-3 py-1.5 rounded text-xs font-medium border transition-colors ${
                workspaceMode === modeKey
                  ? 'bg-primary text-background border-primary'
                  : 'bg-background text-muted border-borders hover:text-textMain'
              }`}
            >
              {modeLabel}
            </button>
          ))}
        </div>
        {userRole && (
          <span className="text-[11px] font-mono text-muted">
            role: <span className="text-primary">{userRole}</span>
          </span>
        )}
      </nav>

      {workspaceMode === 'lessons' && (
        <div className="flex-1 p-4 overflow-y-auto">
          <LessonPlayer
            learnerId={activeLearnerId}
            initialLessonId={focusedLessonId}
            onOpenChallenge={(taskId) => {
              const found = tasksById[taskId];
              if (found) selectTask(found);
              setWorkspaceMode('challenges');
            }}
            onProgressUpdated={() => {
              if (activeLearnerId) loadLearnerData(activeLearnerId);
            }}
          />
        </div>
      )}

      {workspaceMode === 'visualizations' && (
        <div className="flex-1 p-4 overflow-y-auto">
          <QuantumVisualLab />
        </div>
      )}

      {workspaceMode === 'algorithms' && (
        <div className="flex-1 p-4 overflow-y-auto">
          <AlgorithmPlayground
            onPracticeChallenge={(taskId) => {
              const found = tasksById[taskId];
              if (found) selectTask(found);
              setWorkspaceMode('challenges');
            }}
          />
        </div>
      )}

      {workspaceMode === 'tutor' && (
        <div className="flex-1 p-4 overflow-y-auto max-w-4xl w-full mx-auto">
          <QuantumTutorPanel
            learnerId={activeLearnerId || undefined}
            circuit={submissionMode === 'circuit' ? circuitDraft : null}
            code={submissionMode === 'code' ? codeDraft : undefined}
            taskId={activeTask?.task_id}
            lessonId={focusedLessonId}
          />
        </div>
      )}

      {/* Main 3-Column Adaptive Workspace */}
      {workspaceMode === 'challenges' && (
      <div className="flex-1 grid grid-cols-1 lg:grid-cols-12 gap-4 p-4 overflow-y-auto">
        {/* Left Column: Profile, Recommendations, Challenge Generator, Tasks */}
        <aside className="lg:col-span-3 flex flex-col gap-4">
          {profile && (
            <div className="panel p-4">
              <div className="flex items-center justify-between mb-2">
                <div>
                  <h2 className="text-sm font-semibold text-textMain">{profile.display_name}</h2>
                  <p className="text-xs text-muted font-mono">{profile.learner_id}</p>
                </div>
                <span className="text-xs px-2 py-0.5 rounded bg-primary/20 text-primary capitalize">
                  {profile.experience_level}
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2 mt-3 text-center">
                <div className="bg-background rounded p-2 border border-borders">
                  <div className="text-lg font-bold text-primary">
                    {profile.overall_mastery_percent}%
                  </div>
                  <div className="text-[11px] text-muted">Mastery</div>
                </div>
                <div className="bg-background rounded p-2 border border-borders">
                  <div className="text-lg font-bold text-success">
                    {profile.mastered_concepts}/{profile.total_concepts}
                  </div>
                  <div className="text-[11px] text-muted">Mastered</div>
                </div>
                <div className="bg-background rounded p-2 border border-borders">
                  <div className="text-lg font-bold text-textMain">{profile.total_attempts}</div>
                  <div className="text-[11px] text-muted">Attempts</div>
                </div>
              </div>
            </div>
          )}

          {/* Dynamic Challenge Generator (Feature 5) */}
          <div className="panel p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-primary">
                Challenge Generator
              </h2>
              <span className="text-[10px] text-muted">Aer Validated</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <select
                value={genConceptId}
                onChange={(e) => setGenConceptId(e.target.value)}
                className="bg-background text-xs border border-borders rounded px-2 py-1.5 outline-none focus:border-primary"
              >
                <option value="">Auto-Target Gap</option>
                {curriculum?.concepts.map((c) => (
                  <option key={c.concept_id} value={c.concept_id}>
                    {c.name}
                  </option>
                ))}
              </select>
              <select
                value={genCategory}
                onChange={(e) => setGenCategory(e.target.value as ChallengeCategory)}
                className="bg-background text-xs border border-borders rounded px-2 py-1.5 outline-none focus:border-primary"
              >
                <option value="circuit_construction">Circuit Build</option>
                <option value="debugging">Debugging</option>
                <option value="optimization">Optimization</option>
                <option value="probability">Probability</option>
                <option value="mcq">Concept MCQ</option>
              </select>
            </div>
            <button
              onClick={handleGenerateChallenge}
              disabled={isGenerating || !activeLearnerId}
              className="w-full btn-primary text-xs py-1.5 disabled:opacity-50"
            >
              {isGenerating ? 'Synthesizing & Validating...' : 'Generate Validated Challenge'}
            </button>
            {generatedPreview && (
              <div className="text-[11px] bg-success/10 border border-success/30 rounded p-2 text-success">
                Verified: schema={String(generatedPreview.validation.schema_valid)}, aer=
                {String(generatedPreview.validation.simulation_succeeded)}, ref_pass=
                {String(generatedPreview.validation.reference_passed)}
              </div>
            )}
          </div>

          {/* Transparent Rule-Based Recommendations */}
          <div className="panel p-4 flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-primary">
                Recommended Next
              </h2>
              <span className="text-[10px] text-muted font-mono">
                {recommendations?.strategy || 'rule_based_v2'}
              </span>
            </div>

            {recommendations?.items.map((item: RecommendationItem) => {
              const isSelected = item.task_id === activeTask?.task_id;
              const isExpanded = expandedRecId === item.task_id;
              return (
                <div
                  key={item.task_id}
                  className={`rounded border p-3 transition-colors ${
                    isSelected
                      ? 'bg-primary/10 border-primary'
                      : 'bg-background border-borders hover:border-primary/50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span
                      className={`text-[10px] font-semibold uppercase px-1.5 py-0.5 rounded ${
                        CATEGORY_BADGE[item.category] || 'bg-borders text-muted'
                      }`}
                    >
                      #{item.rank} {item.category}
                    </span>
                    <span className="text-[11px] font-mono text-muted">
                      {item.priority_score.toFixed(1)} | P(pass){' '}
                      {Math.round(item.predicted_success_prob * 100)}%
                    </span>
                  </div>

                  <button
                    onClick={() => {
                      if (item.activity_type === 'lesson' && item.lesson_id) {
                        setFocusedLessonId(item.lesson_id);
                        setWorkspaceMode('lessons');
                        return;
                      }
                      if (item.activity_type === 'algorithm') {
                        setWorkspaceMode('algorithms');
                        return;
                      }
                      const found = tasksById[item.task_id];
                      if (found) selectTask(found);
                    }}
                    className="text-left w-full"
                  >
                    <div className="text-sm font-medium text-textMain hover:text-primary">
                      {item.title}
                    </div>
                    <div className="text-xs text-muted mt-0.5">
                      {item.activity_type ? `[${item.activity_type}] ` : ''}
                      {item.concept_name} · L{item.difficulty} · {item.task_type}
                    </div>
                  </button>

                  {item.target_misconception && (
                    <div className="mt-1.5 text-[11px] text-warning font-medium">
                      Addresses: {item.target_misconception}
                    </div>
                  )}

                  <p className="text-xs text-muted mt-1.5 leading-relaxed">{item.rationale}</p>

                  <button
                    onClick={() => setExpandedRecId(isExpanded ? null : item.task_id)}
                    className="text-[11px] text-primary hover:underline mt-2"
                  >
                    {isExpanded ? 'Hide score math' : 'Inspect rule scores'}
                  </button>

                  {isExpanded && (
                    <div className="mt-2 pt-2 border-t border-borders grid grid-cols-2 gap-1 text-[11px] font-mono text-muted">
                      <span>need: {item.score_breakdown.need_score.toFixed(2)}</span>
                      <span>zpd_fit: {item.score_breakdown.zpd_fit.toFixed(2)}</span>
                      <span>prereq: {item.score_breakdown.prereq_readiness.toFixed(2)}</span>
                      <span>novelty: {item.score_breakdown.novelty.toFixed(2)}</span>
                      <span>mis_boost: {item.score_breakdown.misconception_boost.toFixed(2)}</span>
                      <span>unlock: {item.score_breakdown.unlock_impact.toFixed(2)}</span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* All Curriculum Tasks */}
          <div className="panel p-4">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-muted mb-3">
              All Tasks ({curriculum?.tasks.length || 0})
            </h2>
            <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
              {curriculum?.tasks.map((task) => (
                <button
                  key={task.task_id}
                  onClick={() => selectTask(task)}
                  className={`w-full text-left px-2.5 py-2 rounded text-xs border transition-colors ${
                    task.task_id === activeTask?.task_id
                      ? 'bg-primary/15 border-primary text-textMain'
                      : 'bg-background border-borders text-muted hover:text-textMain'
                  }`}
                >
                  <div className="font-medium text-textMain flex items-center justify-between gap-1">
                    <span>{task.title}</span>
                    {task.source !== 'curated' && (
                      <span className="text-[9px] px-1 rounded bg-primary/20 text-primary">GEN</span>
                    )}
                  </div>
                  <div className="text-[11px] text-muted flex justify-between mt-0.5">
                    <span>{task.concept_id}</span>
                    <span>
                      L{task.difficulty} · {task.category}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </div>
        </aside>

        {/* Center Column: Interactive Quantum Task & Live Diagnosis / Trace */}
        <main className="lg:col-span-5 flex flex-col gap-4">
          {activeTask ? (
            <div className="panel p-5 flex flex-col gap-4">
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-borders pb-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2 mb-1">
                    <span className="text-xs px-2 py-0.5 rounded bg-primary/20 text-primary font-mono">
                      {activeTask.concept_id}
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded bg-borders text-muted">
                      Difficulty {activeTask.difficulty}/4
                    </span>
                    <span className="text-xs px-2 py-0.5 rounded bg-borders text-muted capitalize">
                      {activeTask.category.replace('_', ' ')}
                    </span>
                  </div>
                  <h1 className="text-lg font-semibold text-textMain">{activeTask.title}</h1>
                </div>

                <div className="flex flex-wrap gap-2">
                  {(activeTask.hint_count ?? activeTask.hints.length ?? 3) > 0 && (
                    <button
                      onClick={handleRequestHint}
                      disabled={
                        isRequestingHint ||
                        hintResponses.length >= (activeTask.hint_count ?? activeTask.hints.length ?? 3)
                      }
                      className="btn-secondary text-xs py-1.5 px-3 disabled:opacity-50"
                    >
                      {isRequestingHint
                        ? 'Fetching Hint...'
                        : `Request Hint (${hintResponses.length}/${
                            activeTask.hint_count ?? activeTask.hints.length ?? 3
                          })`}
                    </button>
                  )}
                  <button
                    onClick={handleRevealSolution}
                    disabled={isRevealingSolution}
                    className="btn-secondary text-xs py-1.5 px-3 disabled:opacity-50"
                  >
                    {isRevealingSolution ? 'Checking...' : 'Solution'}
                  </button>
                </div>
              </div>

              <p className="text-sm text-textMain leading-relaxed">{activeTask.prompt}</p>

              {(activeTask.expected_behavior ||
                (activeTask.visible_test_cases && activeTask.visible_test_cases.length > 0)) && (
                <div className="bg-background border border-borders rounded p-3 text-xs space-y-1.5">
                  {activeTask.expected_behavior && (
                    <p className="text-muted">
                      <span className="font-semibold text-textMain">Expected Behavior: </span>
                      {activeTask.expected_behavior}
                    </p>
                  )}
                  {activeTask.visible_test_cases && activeTask.visible_test_cases.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {activeTask.visible_test_cases.map((tc) => (
                        <span
                          key={tc.case_id}
                          className="px-2 py-0.5 rounded bg-panels border border-borders text-[11px] text-muted"
                        >
                          Visible test: {tc.name}
                        </span>
                      ))}
                      {(activeTask.hidden_test_count ?? 0) > 0 && (
                        <span className="px-2 py-0.5 rounded bg-primary/15 border border-primary/30 text-[11px] text-primary">
                          +{activeTask.hidden_test_count} hidden simulator test(s)
                        </span>
                      )}
                    </div>
                  )}
                </div>
              )}

              {hintResponses.length > 0 && (
                <div className="bg-warning/10 border border-warning/30 rounded p-3 space-y-1.5">
                  <div className="text-xs font-semibold text-warning">
                    Progressive Hints Used: {hintResponses[hintResponses.length - 1].hints_used_total}{' '}
                    (penalty: -{hintResponses[hintResponses.length - 1].score_penalty_percent}% max mastery credit)
                  </div>
                  {hintResponses.map((h) => (
                    <p key={h.level} className="text-xs text-textMain">
                      Level {h.level}: {h.hint_text}
                    </p>
                  ))}
                </div>
              )}

              {solutionResponse && (
                <div
                  className={`border rounded p-3 text-xs space-y-2 ${
                    solutionResponse.unlocked
                      ? 'bg-success/10 border-success/40'
                      : 'bg-background border-borders'
                  }`}
                >
                  <div className="font-semibold text-textMain">
                    {solutionResponse.unlocked ? 'Verified Solution Unlocked' : 'Solution Locked'}
                  </div>
                  <p className="text-muted">{solutionResponse.message}</p>
                  {solutionResponse.unlocked && solutionResponse.explanation && (
                    <p className="text-textMain">{solutionResponse.explanation}</p>
                  )}
                  {solutionResponse.unlocked && solutionResponse.solution_code && (
                    <pre className="p-2 rounded bg-background border border-borders font-mono text-[11px] overflow-x-auto">
                      {solutionResponse.solution_code}
                    </pre>
                  )}
                </div>
              )}

              {activeTask.task_type !== 'assessment' ? (
                <div className="flex flex-col gap-3">
                  <div className="flex items-center justify-between border-b border-borders pb-2">
                    <div className="flex gap-2">
                      <button
                        onClick={() => setSubmissionMode('circuit')}
                        className={`text-xs px-3 py-1 rounded ${
                          submissionMode === 'circuit'
                            ? 'bg-primary text-white'
                            : 'bg-background text-muted hover:text-textMain'
                        }`}
                      >
                        Visual Circuit Builder
                      </button>
                      <button
                        onClick={() => setSubmissionMode('code')}
                        className={`text-xs px-3 py-1 rounded ${
                          submissionMode === 'code'
                            ? 'bg-primary text-white'
                            : 'bg-background text-muted hover:text-textMain'
                        }`}
                      >
                        Qiskit Code Sandbox
                      </button>
                    </div>
                    <Link
                      href={`/development?taskId=${encodeURIComponent(activeTask.task_id)}`}
                      className="text-xs text-primary hover:underline"
                    >
                      Open in Dev Lab →
                    </Link>
                  </div>

                  {submissionMode === 'circuit' ? (
                    <div className="h-[350px] bg-background border border-borders rounded p-2">
                      <CircuitBuilder circuit={circuitDraft} onChange={setCircuitDraft} />
                    </div>
                  ) : (
                    <div className="h-[350px] bg-background border border-borders rounded p-2">
                      <CodeEditor
                        code={codeDraft}
                        onChange={(val) => setCodeDraft(val || '')}
                        onRun={handleSubmitAttempt}
                        isLoading={isSubmitting}
                      />
                    </div>
                  )}

                  <div className="flex items-center justify-between">
                    <button
                      onClick={() => {
                        setCircuitDraft(
                          activeTask.starter_circuit
                            ? JSON.parse(JSON.stringify(activeTask.starter_circuit))
                            : { ...EMPTY_CIRCUIT }
                        );
                        setCodeDraft(
                          activeTask.starter_code || 'circuit = QuantumCircuit(1, 1)\n'
                        );
                      }}
                      className="btn-secondary text-xs py-2 px-3"
                    >
                      Reset Starter
                    </button>
                    <button
                      onClick={handleSubmitAttempt}
                      disabled={isSubmitting}
                      className="btn-primary text-sm py-2 px-5 disabled:opacity-50"
                    >
                      {isSubmitting
                        ? 'Evaluating & Diagnosing...'
                        : submissionMode === 'code'
                        ? 'Run Code & Update Mastery'
                        : 'Submit Circuit & Update Mastery'}
                    </button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-col gap-3">
                  <div className="space-y-2">
                    {activeTask.assessment_options.map((opt, idx) => (
                      <label
                        key={idx}
                        className={`flex items-start gap-3 p-3 rounded border cursor-pointer transition-colors ${
                          selectedOption === idx
                            ? 'bg-primary/15 border-primary text-textMain'
                            : 'bg-background border-borders text-muted hover:text-textMain'
                        }`}
                      >
                        <input
                          type="radio"
                          name="assessment-option"
                          checked={selectedOption === idx}
                          onChange={() => setSelectedOption(idx)}
                          className="mt-1 accent-primary"
                        />
                        <span className="text-sm">{opt}</span>
                      </label>
                    ))}
                  </div>
                  <div className="flex justify-end">
                    <button
                      onClick={handleSubmitAttempt}
                      disabled={isSubmitting || selectedOption === null}
                      className="btn-primary text-sm py-2 px-5 disabled:opacity-50"
                    >
                      {isSubmitting ? 'Checking Answer...' : 'Submit Answer & Update Mastery'}
                    </button>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="panel p-8 text-center text-muted text-sm">
              {isLoading ? 'Loading curriculum...' : 'Select a task from the left panel to begin.'}
            </div>
          )}

          {/* Immediate Grading, Misconception Diagnosis & Rule Trace */}
          {lastSubmission && (
            <div
              className={`panel p-4 border-l-4 ${
                lastSubmission.attempt.passed ? 'border-l-success' : 'border-l-error'
              }`}
            >
              <div className="flex items-center justify-between mb-2">
                <span
                  className={`text-sm font-semibold ${
                    lastSubmission.attempt.passed ? 'text-success' : 'text-error'
                  }`}
                >
                  {lastSubmission.attempt.passed ? 'Passed' : 'Needs Review'} (Score{' '}
                  {Math.round(lastSubmission.attempt.score * 100)}%)
                </span>
                {lastSubmission.attempt.evaluation.state_fidelity !== null && (
                  <span className="text-xs font-mono text-muted">
                    Fidelity: {lastSubmission.attempt.evaluation.state_fidelity.toFixed(4)}
                  </span>
                )}
              </div>

              <p className="text-xs text-textMain mb-3">
                {lastSubmission.attempt.evaluation.feedback}
              </p>

              {/* Detected Misconception Diagnosis (Feature 3 & D) */}
              {lastSubmission.diagnosis_status === 'insufficient_evidence' &&
                lastSubmission.detected_misconceptions.length === 0 &&
                !lastSubmission.attempt.passed && (
                  <div className="mb-3 p-2.5 rounded bg-background border border-borders text-xs text-muted">
                    <span className="font-semibold text-textMain">Diagnosis: Insufficient Evidence — </span>
                    This attempt did not match a specific recurring misconception signature, so QORA avoided guessing a false misconception. Use a progressive hint or ask the AI Quantum Tutor for step-by-step guidance.
                  </div>
                )}

              {lastSubmission.detected_misconceptions.length > 0 && (
                <div className="mb-3 space-y-2">
                  {lastSubmission.detected_misconceptions.map((mis, idx) => (
                    <div
                      key={mis.misconception_id || idx}
                      className="bg-warning/10 border border-warning/40 rounded p-3 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-warning">
                          Misconception Detected: {mis.title}
                        </span>
                        <span className="font-mono text-[10px] text-muted">
                          Confidence {Math.round(mis.confidence * 100)}%
                        </span>
                      </div>
                      <p className="text-textMain">{mis.corrective_explanation}</p>
                      <p className="text-muted">Recommended: {mis.recommended_action}</p>
                    </div>
                  ))}
                </div>
              )}

              {lastSubmission.attempt.evaluation.test_results &&
                lastSubmission.attempt.evaluation.test_results.length > 0 && (
                  <div className="mb-3 space-y-1">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-muted">
                      Visible &amp; Hidden Simulator Tests (
                      {lastSubmission.attempt.evaluation.earned_points ??
                        Math.round(lastSubmission.attempt.score * 100)}
                      /{lastSubmission.attempt.evaluation.max_score ?? 100} pts)
                    </div>
                    {lastSubmission.attempt.evaluation.test_results.map((tr) => (
                      <div key={tr.case_id} className="text-xs flex items-center gap-2 font-mono">
                        <span className={tr.passed ? 'text-success' : 'text-error'}>
                          {tr.passed ? '[PASS]' : '[FAIL]'}
                        </span>
                        <span className="text-textMain">
                          [{tr.visibility}] {tr.name}:
                        </span>
                        <span className="text-muted">{tr.detail}</span>
                      </div>
                    ))}
                  </div>
                )}

              {lastSubmission.attempt.evaluation.checks.length > 0 && (
                <div className="mb-3 space-y-1">
                  {lastSubmission.attempt.evaluation.checks.map((chk, idx) => (
                    <div key={idx} className="text-xs flex items-center gap-2 font-mono">
                      <span className={chk.passed ? 'text-success' : 'text-error'}>
                        {chk.passed ? '[PASS]' : '[FAIL]'}
                      </span>
                      <span className="text-muted">{chk.detail}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="border-t border-borders pt-3 space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wider text-primary">
                  Transparent Mastery Rule Trace
                </div>
                {lastSubmission.attempt.mastery_traces.map((trace) => (
                  <div
                    key={trace.concept_id}
                    className="bg-background rounded border border-borders p-2.5 text-xs space-y-1"
                  >
                    <div className="flex items-center justify-between font-mono">
                      <span className="text-textMain font-semibold">{trace.concept_id}</span>
                      <span className="text-primary">
                        {Math.round(trace.prior_mastery * 100)}% →{' '}
                        {Math.round(trace.new_mastery * 100)}% ({trace.status_after})
                      </span>
                    </div>
                    <p className="text-muted">{trace.explanation}</p>
                    <div className="flex flex-wrap gap-1 pt-1">
                      {trace.rules_triggered.map((rule) => (
                        <span
                          key={rule}
                          className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-panels border border-borders text-muted"
                        >
                          {rule}
                        </span>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </main>

        {/* Right Column: Analytics Dashboard, Concept Mastery, History, Research Experiments */}
        <section className="lg:col-span-4 panel flex flex-col overflow-hidden">
          <div className="flex border-b border-borders bg-background/50">
            {(
              [
                ['analytics', 'Analytics'],
                ['mastery', '9 Concepts'],
                ['history', `Attempts (${attempts.length})`],
                ['baseline', 'Experiments'],
                ...(userRole === 'instructor' || userRole === 'researcher' || userRole === 'admin'
                  ? ([['cohort', 'Cohort']] as const)
                  : []),
              ] as Array<
                ['analytics' | 'mastery' | 'history' | 'baseline' | 'cohort', string]
              >
            ).map(([tabKey, label]) => (
              <button
                key={tabKey}
                onClick={() => setRightTab(tabKey)}
                className={`flex-1 py-2.5 text-xs font-medium border-b-2 transition-colors ${
                  rightTab === tabKey
                    ? 'border-primary text-primary'
                    : 'border-transparent text-muted hover:text-textMain'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="flex-1 p-4 overflow-y-auto space-y-3">
            {rightTab === 'analytics' && (
              <LearningAnalytics
                analytics={analytics}
                onPracticeTask={(tid) => {
                  const found = tasksById[tid];
                  if (found) selectTask(found);
                }}
              />
            )}

            {rightTab === 'mastery' &&
              profile?.concept_mastery.map((concept: ConceptMasteryState) => {
                const pct = concept.mastery_percent;
                const isExpanded = expandedConceptId === concept.concept_id;
                return (
                  <div
                    key={concept.concept_id}
                    className="bg-background border border-borders rounded p-3 space-y-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-medium text-textMain">
                          {concept.concept_name}
                        </div>
                        <div className="text-[11px] text-muted">
                          Level {concept.level} ·{' '}
                          {concept.prerequisites_met ? 'Unlocked' : 'Prerequisites pending'}
                        </div>
                      </div>
                      <span
                        className={`text-[10px] font-semibold uppercase px-2 py-0.5 rounded ${
                          STATUS_BADGE[concept.status]
                        }`}
                      >
                        {concept.status_label}
                      </span>
                    </div>

                    <div className="w-full h-2 bg-panels rounded overflow-hidden border border-borders">
                      <div
                        className="h-full bg-primary transition-all duration-300"
                        style={{ width: `${pct}%` }}
                      />
                    </div>

                    <div className="flex items-center justify-between text-[11px] text-muted font-mono">
                      <span>
                        Rule: {pct}% | BKT: {Math.round(concept.bkt_mastery * 100)}%
                      </span>
                      <span>
                        {concept.success_count}/{concept.attempt_count} passed
                      </span>
                    </div>

                    {concept.rule_breakdown && (
                      <div>
                        <button
                          onClick={() =>
                            setExpandedConceptId(isExpanded ? null : concept.concept_id)
                          }
                          className="text-[11px] text-primary hover:underline"
                        >
                          {isExpanded ? 'Hide rule breakdown' : 'Show rule breakdown'}
                        </button>
                        {isExpanded && (
                          <div className="mt-2 pt-2 border-t border-borders text-[11px] font-mono text-muted space-y-1">
                            <div>
                              weighted_acc: {concept.rule_breakdown.weighted_accuracy} |
                              last_effective: {concept.rule_breakdown.last_effective_score}
                            </div>
                            <div>
                              decay: {concept.rule_breakdown.decay_applied} | hint_pen:{' '}
                              {concept.rule_breakdown.hint_penalty_last} | streak:{' '}
                              {concept.rule_breakdown.streak_bonus_last}
                            </div>
                            <div className="flex flex-wrap gap-1 pt-1">
                              {concept.rule_breakdown.rules_triggered.map((r) => (
                                <span
                                  key={r}
                                  className="px-1.5 py-0.5 bg-panels border border-borders rounded text-[10px]"
                                >
                                  {r}
                                </span>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}

            {rightTab === 'history' && (
              <div className="space-y-2.5">
                {attempts.length === 0 ? (
                  <p className="text-xs text-muted">
                    No persisted attempts yet. Submit a circuit, code, or quiz task to start tracking.
                  </p>
                ) : (
                  [...attempts].reverse().map((att) => (
                    <div
                      key={att.attempt_id}
                      className="bg-background border border-borders rounded p-3 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-textMain">
                          {tasksById[att.task_id]?.title || att.task_id}
                        </span>
                        <span className={att.passed ? 'text-success font-mono' : 'text-error font-mono'}>
                          {att.passed ? 'PASS' : 'FAIL'} ({Math.round(att.score * 100)}%)
                        </span>
                      </div>
                      <div className="text-[11px] text-muted font-mono">
                        [{att.submission_type}] {att.primary_concept_id}:{' '}
                        {Math.round((att.mastery_before[att.primary_concept_id] ?? 0) * 100)}% →{' '}
                        {Math.round((att.mastery_after[att.primary_concept_id] ?? 0) * 100)}% ·
                        hints {att.hints_used}
                      </div>
                      {att.misconceptions.length > 0 && (
                        <div className="text-[11px] text-warning">
                          Diagnosis: {att.misconceptions.map((m) => m.title).join(', ')}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {rightTab === 'baseline' && (
              <div className="space-y-4">
                {replayMetrics && (
                  <div className="bg-background border border-borders rounded p-3 space-y-2">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-textMain">
                        Replay Audit (Rule vs BKT)
                      </h3>
                      <span
                        className={`text-[10px] font-mono px-2 py-0.5 rounded ${
                          replayMetrics.determinism_verified
                            ? 'bg-success/20 text-success'
                            : 'bg-error/20 text-error'
                        }`}
                      >
                        {replayMetrics.determinism_verified ? 'DETERMINISTIC' : 'MISMATCH'}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-2 text-xs font-mono">
                      <div className="p-2 bg-panels rounded">
                        <div className="text-muted text-[10px]">Rule Acc / Brier</div>
                        <div>
                          {(replayMetrics.outcome_accuracy * 100).toFixed(1)}% /{' '}
                          {replayMetrics.brier_score.toFixed(3)}
                        </div>
                      </div>
                      <div className="p-2 bg-panels rounded">
                        <div className="text-muted text-[10px]">BKT Acc / Brier</div>
                        <div>
                          {(replayMetrics.bkt_accuracy * 100).toFixed(1)}% /{' '}
                          {replayMetrics.bkt_brier_score.toFixed(3)}
                        </div>
                      </div>
                      <div className="p-2 bg-panels rounded">
                        <div className="text-muted text-[10px]">Log Loss</div>
                        <div>{replayMetrics.log_loss.toFixed(4)}</div>
                      </div>
                      <div className="p-2 bg-panels rounded">
                        <div className="text-muted text-[10px]">Prereq Compliance</div>
                        <div>{(replayMetrics.prereq_compliance_rate * 100).toFixed(1)}%</div>
                      </div>
                    </div>
                  </div>
                )}

                <div className="bg-background border border-borders rounded p-3 space-y-3">
                  <div className="flex items-center justify-between">
                    <div>
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-primary">
                        Experiments 1–5 Suite
                      </h3>
                      <p className="text-[11px] text-muted mt-0.5">
                        Reproducible Phase 3 evaluation (seed=42)
                      </p>
                    </div>
                    <button
                      onClick={handleRunExperiments}
                      disabled={isBenchmarking}
                      className="btn-primary text-xs py-1.5 px-3 disabled:opacity-50"
                    >
                      {isBenchmarking ? 'Running...' : 'Run Experiments 1–5'}
                    </button>
                  </div>

                  {experiments && (
                    <div className="space-y-3 text-xs">
                      <div>
                        <div className="font-semibold text-textMain mb-1">
                          Exp 1: Adaptive Effectiveness (Rule vs BKT vs Static vs Random)
                        </div>
                        <div className="overflow-x-auto">
                          <table className="w-full text-[11px] font-mono text-left">
                            <thead>
                              <tr className="border-b border-borders text-muted">
                                <th className="py-1 pr-2">Policy</th>
                                <th className="py-1 px-1">Mastery</th>
                                <th className="py-1 px-1">Viol</th>
                                <th className="py-1 pl-1">AUC</th>
                              </tr>
                            </thead>
                            <tbody>
                              {experiments.experiment_1_adaptive_effectiveness.policies.map((p) => (
                                <tr key={p.policy_name} className="border-b border-borders/50">
                                  <td className="py-1 pr-2 text-textMain">{p.policy_name}</td>
                                  <td className="py-1 px-1">{p.mean_final_mastery.toFixed(3)}</td>
                                  <td className="py-1 px-1">{p.prereq_violation_rate.toFixed(3)}</td>
                                  <td className="py-1 pl-1">
                                    {p.roc_auc !== null ? p.roc_auc.toFixed(3) : 'N/A'}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>

                      <div className="p-2 bg-panels rounded border border-borders font-mono text-[11px]">
                        <div className="font-semibold text-textMain font-sans mb-1">
                          Exp 2: Misconception Detection ({experiments.experiment_2_misconception_detection.total_cases} cases)
                        </div>
                        Acc: {experiments.experiment_2_misconception_detection.accuracy.toFixed(3)} |
                        P: {experiments.experiment_2_misconception_detection.macro_precision.toFixed(3)} |
                        R: {experiments.experiment_2_misconception_detection.macro_recall.toFixed(3)} |
                        F1: {experiments.experiment_2_misconception_detection.macro_f1.toFixed(3)}
                      </div>

                      <div className="p-2 bg-panels rounded border border-borders font-mono text-[11px]">
                        <div className="font-semibold text-textMain font-sans mb-1">
                          Exp 3: Challenge Validation ({experiments.experiment_3_challenge_validation.total_generated} generated)
                        </div>
                        Schema: {(experiments.experiment_3_challenge_validation.schema_validation_rate * 100).toFixed(0)}% |
                        Aer: {(experiments.experiment_3_challenge_validation.simulation_success_rate * 100).toFixed(0)}% |
                        Reject Bad: {(experiments.experiment_3_challenge_validation.invalid_candidate_rejection_rate * 100).toFixed(0)}%
                      </div>

                      <div className="p-2 bg-panels rounded border border-borders text-[11px] space-y-1">
                        <div className="font-semibold text-textMain">
                          Exp 4: Rule-Based vs BKT Mastery Prediction (
                          {experiments.experiment_4_mastery_prediction.total_predictions} preds)
                        </div>
                        <div className="font-mono text-muted">
                          Rule Acc: {(experiments.experiment_4_mastery_prediction.rule_based_accuracy * 100).toFixed(1)}%
                          (ECE {experiments.experiment_4_mastery_prediction.rule_based_ece.toFixed(3)}) |
                          BKT Acc: {(experiments.experiment_4_mastery_prediction.bkt_accuracy * 100).toFixed(1)}%
                          (ECE {experiments.experiment_4_mastery_prediction.bkt_ece.toFixed(3)})
                        </div>
                        <p className="text-muted">
                          {experiments.experiment_4_mastery_prediction.summary}
                        </p>
                      </div>

                      <div className="p-2 bg-panels rounded border border-borders text-[11px]">
                        <div className="font-semibold text-textMain mb-1">
                          Exp 5: Personalized Recommendation Quality
                        </div>
                        <p className="text-muted">
                          {experiments.experiment_5_recommendation_quality.summary}
                        </p>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}

            {rightTab === 'cohort' && <InstructorCohortAnalytics data={cohortAnalytics} />}
          </div>
        </section>
      </div>
      )}
    </div>
  );
}
