'use client';

import React, { useEffect, useState } from 'react';
import {
  AdaptiveAPI,
  LessonListItem,
  LessonProgressUpdateResponse,
  LessonStage,
} from '@/lib/adaptiveClient';
import { QuantumAPI, SimulateResponse } from '@/lib/apiClient';
import { CircuitCanvas } from '@/components/circuit/CircuitCanvas';
import { Histogram } from '@/components/Charts';
import { QuantumVisualLab } from '@/components/QuantumVisualLab';
import { QuantumTutorPanel } from '@/components/QuantumTutorPanel';

const STAGES: Array<{ id: LessonStage; label: string }> = [
  { id: 'explanation', label: '1. Explanation' },
  { id: 'math', label: '2. Math Representation' },
  { id: 'visualization', label: '3. Interactive Viz' },
  { id: 'circuit', label: '4. Live Circuit' },
  { id: 'quiz', label: '5. Knowledge Check' },
  { id: 'practice', label: '6. Practice Challenge' },
];

interface LessonPlayerProps {
  learnerId: string;
  initialLessonId?: string;
  onOpenChallenge: (taskId: string) => void;
  onProgressUpdated?: () => void;
}

export function LessonPlayer({
  learnerId,
  initialLessonId,
  onOpenChallenge,
  onProgressUpdated,
}: LessonPlayerProps) {
  const [lessons, setLessons] = useState<LessonListItem[]>([]);
  const [selectedLessonId, setSelectedLessonId] = useState<string>(initialLessonId || '');
  const [activeStage, setActiveStage] = useState<LessonStage>('explanation');
  const [quizAnswers, setQuizAnswers] = useState<Record<string, number>>({});
  const [quizResult, setQuizResult] = useState<LessonProgressUpdateResponse | null>(null);
  const [demoSim, setDemoSim] = useState<SimulateResponse | null>(null);
  const [demoSimLoading, setDemoSimLoading] = useState(false);
  const [savingStage, setSavingStage] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadLessons = async () => {
    try {
      const list = await AdaptiveAPI.listLessons(learnerId || undefined);
      setLessons(list);
      if (initialLessonId && list.some((l) => l.lesson.lesson_id === initialLessonId)) {
        setSelectedLessonId(initialLessonId);
      } else if (!selectedLessonId && list.length > 0) {
        setSelectedLessonId(list[0].lesson.lesson_id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load structured lessons.');
    }
  };

  useEffect(() => {
    loadLessons();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [learnerId, initialLessonId]);

  const activeItem =
    lessons.find((l) => l.lesson.lesson_id === selectedLessonId) || lessons[0] || null;

  useEffect(() => {
    setQuizAnswers({});
    setQuizResult(null);
    setDemoSim(null);
    setActiveStage('explanation');
  }, [activeItem?.lesson.lesson_id]);

  const markStageCompleted = async (stage: LessonStage, submitQuiz?: Record<string, number>) => {
    if (!activeItem || !learnerId) return;
    setSavingStage(true);
    setError(null);
    try {
      const res = await AdaptiveAPI.updateLessonProgress(activeItem.lesson.lesson_id, {
        learner_id: learnerId,
        stage,
        quiz_answers: submitQuiz,
      });
      setLessons((prev) =>
        prev.map((item) =>
          item.lesson.lesson_id === activeItem.lesson.lesson_id
            ? { ...item, progress: res.progress }
            : item
        )
      );
      if (submitQuiz) {
        setQuizResult(res);
      }
      if (onProgressUpdated) {
        onProgressUpdated();
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not update lesson progress.');
    } finally {
      setSavingStage(false);
    }
  };

  const runDemoCircuit = async () => {
    if (!activeItem) return;
    setDemoSimLoading(true);
    setError(null);
    try {
      const res = await QuantumAPI.simulate({
        circuit: activeItem.lesson.demo_circuit,
        backend: 'aer',
        shots: 1024,
      });
      setDemoSim(res);
      await markStageCompleted('circuit');
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Demo circuit simulation failed.');
    } finally {
      setDemoSimLoading(false);
    }
  };

  const handleStageSelect = async (stage: LessonStage) => {
    setActiveStage(stage);
    if (stage !== 'quiz' && activeItem && !activeItem.progress?.completed_stages?.includes(stage)) {
      await markStageCompleted(stage);
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      {/* Structured 9-Concept Lesson Sidebar */}
      <div className="lg:col-span-4 space-y-2">
        {lessons.map(({ lesson, progress }) => {
          const active = activeItem?.lesson.lesson_id === lesson.lesson_id;
          const stageCount = progress?.completed_stages?.length ?? 0;
          return (
            <button
              key={lesson.lesson_id}
              type="button"
              onClick={() => setSelectedLessonId(lesson.lesson_id)}
              className={`w-full text-left p-3 rounded-lg border transition-colors ${
                active ? 'bg-primary/15 border-primary' : 'bg-panels border-borders hover:border-primary/40'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-textMain">{lesson.title}</span>
                <span
                  className={`text-[10px] px-2 py-0.5 rounded border ${
                    progress?.completed
                      ? 'bg-success/15 border-success/40 text-success'
                      : 'bg-background border-borders text-muted'
                  }`}
                >
                  {progress?.completed ? 'Completed' : `${stageCount}/6 stages`}
                </span>
              </div>
              <div className="text-[11px] text-muted mt-1 flex items-center justify-between">
                <span>{lesson.difficulty_tier}</span>
                <span>~{lesson.estimated_minutes} min</span>
              </div>
            </button>
          );
        })}
      </div>

      {/* Active 6-Stage Lesson Body */}
      <div className="lg:col-span-8 space-y-4">
        {error && (
          <div className="p-3 rounded bg-error/10 border border-error/40 text-error text-xs">{error}</div>
        )}

        {activeItem && (
          <div className="bg-panels border border-borders rounded-lg p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-lg font-bold text-textMain">{activeItem.lesson.title}</h2>
                <p className="text-xs text-muted">
                  Concept: <span className="font-mono">{activeItem.lesson.concept_id}</span> ·{' '}
                  {activeItem.lesson.difficulty_tier}
                </p>
              </div>
              <button
                type="button"
                disabled={savingStage}
                onClick={() => markStageCompleted(activeStage)}
                className="px-3 py-1 rounded bg-background border border-borders text-xs text-muted hover:text-textMain"
              >
                {savingStage ? 'Saving...' : 'Mark Stage Complete'}
              </button>
            </div>

            {/* 6-Stage Progress Stepper */}
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-1.5">
              {STAGES.map((stg) => {
                const done = activeItem.progress?.completed_stages?.includes(stg.id);
                const isCurrent = activeStage === stg.id;
                return (
                  <button
                    key={stg.id}
                    type="button"
                    onClick={() => handleStageSelect(stg.id)}
                    className={`px-2 py-2 rounded text-[11px] font-medium border text-center transition-colors ${
                      isCurrent
                        ? 'bg-primary text-background border-primary'
                        : done
                          ? 'bg-success/15 text-success border-success/40'
                          : 'bg-background text-muted border-borders hover:text-textMain'
                    }`}
                  >
                    {stg.label}
                  </button>
                );
              })}
            </div>

            {/* Stage Content */}
            {activeStage === 'explanation' && (
              <div className="space-y-3 text-sm">
                <div className="bg-background border border-borders rounded p-4">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-primary mb-2">
                    Learning Objectives
                  </h4>
                  <ul className="list-disc list-inside text-xs text-textMain/90 space-y-1">
                    {activeItem.lesson.learning_objectives.map((obj, idx) => (
                      <li key={idx}>{obj}</li>
                    ))}
                  </ul>
                </div>
                <div className="bg-background border border-borders rounded p-4 text-xs text-textMain leading-relaxed whitespace-pre-line">
                  {activeItem.lesson.concept_explanation}
                </div>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => handleStageSelect('math')}
                    className="px-4 py-1.5 rounded btn-primary text-xs font-semibold"
                  >
                    Next: Mathematical Formulas
                  </button>
                </div>
              </div>
            )}

            {activeStage === 'math' && (
              <div className="space-y-3">
                {activeItem.lesson.mathematical_formulas.map((f, idx) => (
                  <div key={idx} className="bg-background border border-borders rounded p-4 space-y-1.5">
                    <div className="text-xs font-semibold text-primary">{f.title}</div>
                    <div className="font-mono text-sm text-textMain bg-panels/60 px-3 py-2 rounded border border-borders/70">
                      {f.expression}
                    </div>
                    <p className="text-xs text-muted">{f.interpretation}</p>
                  </div>
                ))}
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => handleStageSelect('visualization')}
                    className="px-4 py-1.5 rounded btn-primary text-xs font-semibold"
                  >
                    Next: Interactive Visualization
                  </button>
                </div>
              </div>
            )}

            {activeStage === 'visualization' && (
              <div className="space-y-3">
                <QuantumVisualLab
                  initialExperimentId={activeItem.lesson.interactive_experiment_id}
                  compact
                />
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => handleStageSelect('circuit')}
                    className="px-4 py-1.5 rounded btn-primary text-xs font-semibold"
                  >
                    Next: Live Circuit Demo
                  </button>
                </div>
              </div>
            )}

            {activeStage === 'circuit' && (
              <div className="space-y-4">
                <p className="text-xs text-textMain bg-background border border-borders rounded p-3">
                  {activeItem.lesson.demo_explanation}
                </p>
                <div className="bg-background border border-borders rounded p-3">
                  <CircuitCanvas
                    circuit={activeItem.lesson.demo_circuit}
                    onCircuitChange={() => {}}
                  />
                </div>
                <div className="flex items-center justify-between">
                  <button
                    type="button"
                    onClick={runDemoCircuit}
                    disabled={demoSimLoading}
                    className="px-4 py-1.5 rounded btn-primary text-xs font-semibold disabled:opacity-50"
                  >
                    {demoSimLoading ? 'Simulating...' : 'Run Demo on AerSimulator'}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleStageSelect('quiz')}
                    className="px-4 py-1.5 rounded bg-background border border-borders text-xs text-primary hover:border-primary"
                  >
                    Next: Knowledge Check Quiz
                  </button>
                </div>

                {demoSim && (
                  <div className="bg-background border border-borders rounded p-3">
                    <Histogram
                      data={demoSim.counts}
                      title="Lesson Circuit Measurement Counts"
                      fillColor="#34d399"
                    />
                  </div>
                )}

                <QuantumTutorPanel
                  learnerId={learnerId}
                  circuit={activeItem.lesson.demo_circuit}
                  lessonId={activeItem.lesson.lesson_id}
                  compact
                />
              </div>
            )}

            {activeStage === 'quiz' && (
              <div className="space-y-4">
                {activeItem.lesson.quiz_questions.map((q, qIdx) => (
                  <div key={q.question_id} className="bg-background border border-borders rounded p-4 space-y-2">
                    <div className="text-xs font-semibold text-textMain">
                      Q{qIdx + 1}. {q.prompt}
                    </div>
                    <div className="space-y-1.5">
                      {q.options.map((opt, optIdx) => (
                        <label
                          key={optIdx}
                          className="flex items-center gap-2 text-xs text-muted hover:text-textMain cursor-pointer"
                        >
                          <input
                            type="radio"
                            name={q.question_id}
                            checked={quizAnswers[q.question_id] === optIdx}
                            onChange={() =>
                              setQuizAnswers((prev) => ({ ...prev, [q.question_id]: optIdx }))
                            }
                            className="accent-primary"
                          />
                          <span>{opt}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                ))}

                <div className="flex items-center justify-between">
                  <button
                    type="button"
                    disabled={
                      savingStage ||
                      activeItem.lesson.quiz_questions.some(
                        (q) => typeof quizAnswers[q.question_id] !== 'number'
                      )
                    }
                    onClick={() => markStageCompleted('quiz', quizAnswers)}
                    className="px-4 py-2 rounded btn-primary text-xs font-semibold disabled:opacity-50"
                  >
                    {savingStage ? 'Grading Quiz...' : 'Submit Knowledge Check'}
                  </button>
                  <button
                    type="button"
                    onClick={() => handleStageSelect('practice')}
                    className="px-4 py-1.5 rounded bg-background border border-borders text-xs text-primary hover:border-primary"
                  >
                    Proceed to Practice Challenge
                  </button>
                </div>

                {quizResult && quizResult.quiz_feedback.length > 0 && (
                  <div className="bg-background border border-borders rounded p-3 space-y-2 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-textMain">
                        Quiz Score: {Math.round((quizResult.progress.quiz_score ?? 0) * 100)}%
                      </span>
                      <span className="text-primary font-semibold">
                        Mastery change: {quizResult.mastery_delta >= 0 ? '+' : ''}
                        {(quizResult.mastery_delta * 100).toFixed(1)}%
                      </span>
                    </div>
                    {quizResult.quiz_feedback.map((fb) => (
                      <div
                        key={fb.question_id}
                        className={`p-2 rounded border ${
                          fb.passed
                            ? 'bg-success/10 border-success/40 text-textMain'
                            : 'bg-error/10 border-error/40 text-textMain'
                        }`}
                      >
                        <span className="font-semibold">{fb.passed ? 'Correct: ' : 'Review: '}</span>
                        {fb.explanation}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {activeStage === 'practice' && (
              <div className="bg-background border border-borders rounded p-5 text-center space-y-3">
                <h4 className="text-sm font-semibold text-textMain">
                  Ready for Hands-On Circuit &amp; Hidden-Test Verification
                </h4>
                <p className="text-xs text-muted max-w-lg mx-auto">
                  Apply everything from {activeItem.lesson.title} in the Challenge Sandbox. Your submission
                  will be tested against both visible and hidden simulator checks with progressive hints available.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    markStageCompleted('practice');
                    onOpenChallenge(activeItem.lesson.practice_task_id);
                  }}
                  className="px-5 py-2 rounded btn-primary text-xs font-semibold"
                >
                  Open Linked Challenge ({activeItem.lesson.practice_task_id})
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
