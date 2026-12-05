'use client';

import React from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { AnalyticsDashboardResponse } from '@/lib/adaptiveClient';

interface LearningAnalyticsProps {
  analytics: AnalyticsDashboardResponse | null;
  onPracticeTask?: (taskId: string) => void;
}

const SHORT_CONCEPT_LABELS: Record<string, string> = {
  qubits_and_states: 'Qubits',
  superposition: 'Superpos.',
  quantum_measurement: 'Measure',
  quantum_gates: 'Gates',
  quantum_circuits: 'Circuits',
  entanglement: 'Entangle',
  quantum_interference: 'Interfere',
  quantum_algorithms: 'Algorithms',
  circuit_optimization: 'Optimize',
};

export function LearningAnalytics({ analytics, onPracticeTask }: LearningAnalyticsProps) {
  if (!analytics) {
    return (
      <div className="text-xs text-muted p-4">
        Analytics will load once a learner profile is active.
      </div>
    );
  }

  const radarData = analytics.concept_mastery.map((c) => ({
    concept: SHORT_CONCEPT_LABELS[c.concept_id] || c.concept_name,
    ruleMastery: c.mastery_percent,
    bktMastery: Math.round(c.bkt_mastery * 100),
  }));

  const diffData = analytics.performance_by_difficulty.map((d) => ({
    level: `L${d.difficulty}`,
    accuracy: Math.round(d.accuracy * 100),
    attempts: d.attempts,
    passed: d.passed,
  }));

  return (
    <div className="space-y-4">
      {/* KPI Overview */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        <div className="bg-background border border-borders rounded p-2.5 text-center">
          <div className="text-lg font-bold text-primary">{analytics.overall_mastery_percent}%</div>
          <div className="text-[11px] text-muted">Overall Mastery</div>
        </div>
        <div className="bg-background border border-borders rounded p-2.5 text-center">
          <div className="text-lg font-bold text-success">
            {Math.round(analytics.overall_accuracy * 100)}%
          </div>
          <div className="text-[11px] text-muted">Accuracy</div>
        </div>
        <div className="bg-background border border-borders rounded p-2.5 text-center">
          <div className="text-lg font-bold text-textMain">{analytics.completed_challenges}</div>
          <div className="text-[11px] text-muted">Completed</div>
        </div>
        <div className="bg-background border border-borders rounded p-2.5 text-center">
          <div className="text-lg font-bold text-warning">{analytics.avg_duration_seconds}s</div>
          <div className="text-[11px] text-muted">Avg Time</div>
        </div>
      </div>

      {/* Radar Chart: 9-Concept Mastery Profile (Rule vs BKT) */}
      <div className="bg-background border border-borders rounded p-3">
        <div className="flex items-center justify-between mb-1">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-textMain">
            Concept Mastery Radar (Rule vs BKT)
          </h3>
          <span className="text-[10px] text-muted">0–100%</span>
        </div>
        <div className="w-full h-56">
          <ResponsiveContainer width="100%" height="100%">
            <RadarChart data={radarData}>
              <PolarGrid stroke="#202A35" />
              <PolarAngleAxis dataKey="concept" tick={{ fill: '#8B98A7', fontSize: 10 }} />
              <PolarRadiusAxis domain={[0, 100]} tick={{ fill: '#8B98A7', fontSize: 9 }} />
              <Radar
                name="Rule Mastery %"
                dataKey="ruleMastery"
                stroke="#7C5CFF"
                fill="#7C5CFF"
                fillOpacity={0.35}
              />
              <Radar
                name="BKT Estimate %"
                dataKey="bktMastery"
                stroke="#22C55E"
                fill="#22C55E"
                fillOpacity={0.18}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#111821',
                  border: '1px solid #202A35',
                  fontSize: '11px',
                  color: '#E6EDF3',
                }}
              />
            </RadarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Line Chart: Mastery Progression Over Attempts */}
      <div className="bg-background border border-borders rounded p-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-textMain mb-2">
          Mastery Progression Timeline
        </h3>
        {analytics.mastery_timeline.length === 0 ? (
          <p className="text-xs text-muted py-4 text-center">
            Submit attempts to plot mastery progression over time.
          </p>
        ) : (
          <div className="w-full h-44">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={analytics.mastery_timeline} margin={{ top: 5, right: 12, left: -15, bottom: 5 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#202A35" />
                <XAxis dataKey="step" stroke="#8B98A7" tick={{ fontSize: 10 }} />
                <YAxis domain={[0, 100]} stroke="#8B98A7" tick={{ fontSize: 10 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#111821',
                    border: '1px solid #202A35',
                    fontSize: '11px',
                    color: '#E6EDF3',
                  }}
                />
                <Line
                  type="monotone"
                  dataKey="overall_mastery_percent"
                  name="Overall %"
                  stroke="#7C5CFF"
                  strokeWidth={2}
                  dot={{ r: 3 }}
                />
                <Line
                  type="monotone"
                  dataKey="primary_mastery_percent"
                  name="Target Concept %"
                  stroke="#22C55E"
                  strokeWidth={2}
                  dot={{ r: 2 }}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      {/* Bar Chart: Performance by Difficulty */}
      <div className="bg-background border border-borders rounded p-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-textMain mb-2">
          Accuracy by Challenge Difficulty
        </h3>
        <div className="w-full h-40">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={diffData} margin={{ top: 5, right: 12, left: -15, bottom: 5 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#202A35" vertical={false} />
              <XAxis dataKey="level" stroke="#8B98A7" tick={{ fontSize: 11 }} />
              <YAxis domain={[0, 100]} stroke="#8B98A7" tick={{ fontSize: 10 }} />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#111821',
                  border: '1px solid #202A35',
                  fontSize: '11px',
                  color: '#E6EDF3',
                }}
              />
              <Bar dataKey="accuracy" name="Accuracy %" fill="#7C5CFF" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Active Misconceptions Diagnostic Summary */}
      <div className="bg-background border border-borders rounded p-3 space-y-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-warning">
          Active Misconceptions ({analytics.active_misconceptions.length})
        </h3>
        {analytics.active_misconceptions.length === 0 ? (
          <p className="text-xs text-muted">No unresolved quantum misconceptions detected.</p>
        ) : (
          analytics.active_misconceptions.map((mis) => (
            <div
              key={mis.misconception_id || `${mis.misconception_code}-${mis.task_id}`}
              className="p-2.5 rounded border border-warning/30 bg-warning/10 text-xs space-y-1"
            >
              <div className="flex items-center justify-between">
                <span className="font-semibold text-warning">{mis.title}</span>
                <span className="font-mono text-[10px] text-muted">
                  conf {Math.round(mis.confidence * 100)}%
                </span>
              </div>
              <p className="text-textMain">{mis.corrective_explanation}</p>
              {mis.recommended_task_id && onPracticeTask && (
                <button
                  onClick={() => onPracticeTask(mis.recommended_task_id as string)}
                  className="text-[11px] text-primary hover:underline mt-1"
                >
                  Practice corrective task ({mis.recommended_task_id}) →
                </button>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
