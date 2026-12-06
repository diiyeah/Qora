'use client';

import React, { useState } from 'react';
import {
  AdaptiveAPI,
  ExplainCircuitResponse,
  TutorAskResponse,
} from '@/lib/adaptiveClient';
import type { CircuitSchema } from '@/lib/apiClient';

interface QuantumTutorPanelProps {
  learnerId?: string;
  circuit?: CircuitSchema | null;
  code?: string;
  taskId?: string | null;
  lessonId?: string | null;
  compact?: boolean;
}

const QUICK_PROMPTS = [
  'Why does my circuit produce these probabilities?',
  'Walk through each gate in my circuit step by step.',
  'Are my qubits entangled or in a separable product state?',
  'How can I optimize circuit depth or CNOT count?',
];

export function QuantumTutorPanel({
  learnerId,
  circuit,
  code,
  taskId,
  lessonId,
  compact = false,
}: QuantumTutorPanelProps) {
  const [question, setQuestion] = useState('');
  const [useLlm, setUseLlm] = useState(false);
  const [askResult, setAskResult] = useState<TutorAskResponse | null>(null);
  const [explainResult, setExplainResult] = useState<ExplainCircuitResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleAsk = async (promptText?: string) => {
    const q = (promptText ?? question).trim();
    if (!q) return;
    setLoading(true);
    setError(null);
    try {
      const res = await AdaptiveAPI.askTutor({
        learner_id: learnerId || undefined,
        question: q,
        circuit: circuit || undefined,
        code: code || undefined,
        task_id: taskId || undefined,
        lesson_id: lessonId || undefined,
        use_llm: useLlm,
      });
      setAskResult(res);
      if (!promptText) {
        setQuestion(q);
      }
    } catch (err: any) {
      setError(err?.message || 'Tutor request failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleExplainCircuit = async () => {
    if (!circuit && !code) {
      setError('Provide a circuit or Qiskit code to explain.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await AdaptiveAPI.explainCircuit({
        circuit: circuit || undefined,
        code: code || undefined,
        task_id: taskId || undefined,
        lesson_id: lessonId || undefined,
        use_llm: useLlm,
      });
      setExplainResult(res);
    } catch (err: any) {
      setError(err?.message || 'Step-by-step explanation failed.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="bg-panels border border-borders rounded-lg p-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-textMain">Circuit-Aware Quantum Tutor</h3>
          <p className="text-[11px] text-muted">
            Deterministic simulator-grounded tutor with optional external LLM phrasing.
          </p>
        </div>
        <label className="flex items-center gap-1.5 text-[11px] text-muted cursor-pointer">
          <input
            type="checkbox"
            checked={useLlm}
            onChange={(e) => setUseLlm(e.target.checked)}
            className="accent-primary"
          />
          Optional LLM
        </label>
      </div>

      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={handleExplainCircuit}
          disabled={loading}
          className="px-2.5 py-1.5 rounded bg-primary/15 border border-primary/40 text-primary text-xs font-medium hover:bg-primary/25 disabled:opacity-50"
        >
          {loading ? 'Analyzing...' : 'Explain Current Circuit'}
        </button>
        {!compact &&
          QUICK_PROMPTS.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => handleAsk(q)}
              disabled={loading}
              className="px-2 py-1 rounded bg-background border border-borders text-[11px] text-muted hover:text-textMain hover:border-primary/40"
            >
              {q}
            </button>
          ))}
      </div>

      <div className="flex gap-2">
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') handleAsk();
          }}
          placeholder="Ask about gate matrices, entanglement, probabilities, or errors..."
          className="flex-1 bg-background border border-borders rounded px-3 py-1.5 text-xs text-textMain focus:outline-none focus:border-primary"
        />
        <button
          type="button"
          onClick={() => handleAsk()}
          disabled={loading || !question.trim()}
          className="px-3 py-1.5 rounded btn-primary text-xs font-semibold disabled:opacity-50"
        >
          Ask
        </button>
      </div>

      {error && (
        <div className="p-2.5 rounded bg-error/10 border border-error/40 text-error text-xs">
          {error}
        </div>
      )}

      {askResult && (
        <div className="bg-background border border-borders rounded p-3 space-y-2">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-semibold text-primary uppercase tracking-wider">
              Tutor Response
            </span>
            <span className="px-2 py-0.5 rounded bg-panels border border-borders text-muted">
              provider: {askResult.provider}
            </span>
          </div>
          <p className="text-xs text-textMain whitespace-pre-line leading-relaxed">
            {askResult.answer}
          </p>

          {askResult.detected_issues.length > 0 && (
            <div className="p-2 rounded bg-error/10 border border-error/30 text-xs space-y-1">
              <div className="font-semibold text-error">Detected Circuit Issues</div>
              <ul className="list-disc list-inside text-textMain/90">
                {askResult.detected_issues.map((issue, idx) => (
                  <li key={idx}>{issue}</li>
                ))}
              </ul>
            </div>
          )}

          {askResult.suggested_next_steps.length > 0 && (
            <div className="text-xs text-muted">
              <span className="font-semibold text-textMain">Next Steps: </span>
              {askResult.suggested_next_steps.join(' · ')}
            </div>
          )}
        </div>
      )}

      {explainResult && (
        <div className="bg-background border border-borders rounded p-3 space-y-2">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-semibold text-textMain">
              Step-by-Step Walkthrough ({explainResult.gate_count} gates, {explainResult.num_qubits} qubits)
            </span>
            <span className="text-muted">provider: {explainResult.provider}</span>
          </div>
          <p className="text-xs text-muted">{explainResult.overall_summary}</p>
          <div className="space-y-1.5 max-h-60 overflow-y-auto pr-1">
            {explainResult.steps.map((s) => (
              <div
                key={s.step}
                className="p-2 rounded border border-borders/70 bg-panels/60 text-[11px] space-y-0.5"
              >
                <div className="flex items-center justify-between font-semibold text-textMain">
                  <span>
                    Step {s.step}: {s.gate.toUpperCase()} on qubit{s.qubits.length > 1 ? 's' : ''} [{s.qubits.join(', ')}]
                  </span>
                  <span className="font-mono text-primary">{s.mathematical_operation}</span>
                </div>
                <div className="text-muted">{s.purpose}</div>
                <div className="text-textMain/90">{s.state_after_summary}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
