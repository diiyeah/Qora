'use client';

import React, { useEffect, useState } from 'react';
import {
  AdaptiveAPI,
  AlgorithmDemoSpec,
  AlgorithmSimulationResponse,
} from '@/lib/adaptiveClient';
import { BlochSphere } from '@/components/BlochSphere';
import { Histogram } from '@/components/Charts';

interface AlgorithmPlaygroundProps {
  onLoadIntoLab?: (alg: AlgorithmDemoSpec) => void;
  onPracticeChallenge?: (taskId: string) => void;
}

export function AlgorithmPlayground({
  onLoadIntoLab,
  onPracticeChallenge,
}: AlgorithmPlaygroundProps) {
  const [algorithms, setAlgorithms] = useState<AlgorithmDemoSpec[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [difficultyFilter, setDifficultyFilter] = useState<string>('');
  const [selectedId, setSelectedId] = useState<string>('bell_state');
  const [paramValues, setParamValues] = useState<number[]>([]);
  const [noiseRate, setNoiseRate] = useState<number>(0);
  const [simOutput, setSimOutput] = useState<AlgorithmSimulationResponse | null>(null);
  const [activeStepIdx, setActiveStepIdx] = useState<number>(0);
  const [loading, setLoading] = useState(false);
  const [simLoading, setSimLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const loadList = async () => {
      setLoading(true);
      setError(null);
      try {
        const items = await AdaptiveAPI.listAlgorithms(
          searchQuery.trim() || undefined,
          difficultyFilter || undefined
        );
        if (!cancelled) {
          setAlgorithms(items);
          if (items.length > 0 && !items.some((a) => a.algorithm_id === selectedId)) {
            setSelectedId(items[0].algorithm_id);
          }
        }
      } catch (err: unknown) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Failed to load algorithm library.');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    };
    loadList();
    return () => {
      cancelled = true;
    };
  }, [searchQuery, difficultyFilter, selectedId]);

  const activeAlgorithm = algorithms.find((a) => a.algorithm_id === selectedId) || algorithms[0] || null;

  useEffect(() => {
    if (!activeAlgorithm) return;
    setParamValues(activeAlgorithm.default_params || []);
    setActiveStepIdx(0);
    // Run baseline simulation automatically on selection
    runSimulation(activeAlgorithm.algorithm_id, activeAlgorithm.default_params || [], noiseRate);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeAlgorithm?.algorithm_id]);

  const runSimulation = async (
    algId: string,
    params: number[],
    noise: number
  ) => {
    setSimLoading(true);
    setError(null);
    try {
      const res = await AdaptiveAPI.simulateAlgorithm(algId, {
        params,
        shots: 1024,
        noise_rate: noise,
        seed: 42,
      });
      setSimOutput(res);
      setActiveStepIdx(Math.max(0, res.step_explanations.length - 1));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to simulate algorithm.');
    } finally {
      setSimLoading(false);
    }
  };

  const stepList = simOutput?.step_explanations || [];
  const currentStep = stepList[activeStepIdx] || stepList[0] || null;

  return (
    <div className="space-y-4">
      <div className="p-2.5 rounded bg-background border border-primary/30 text-[11px] text-muted" role="note">
        Educational demonstrations run on local Qiskit Aer. They do not submit jobs to quantum hardware; see each algorithm&apos;s scope note for toy or reduced examples.
      </div>
      {/* Search + Difficulty Filters */}
      <div className="bg-panels border border-borders rounded-lg p-4 flex flex-wrap gap-3 items-center justify-between">
        <div className="flex-1 min-w-[220px]">
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search 8 algorithms (Bell, Teleportation, Grover, Shor, QFT, VQE, QAOA)..."
            className="w-full bg-background border border-borders rounded px-3 py-1.5 text-xs text-textMain focus:outline-none focus:border-primary"
          />
        </div>
        <select
          value={difficultyFilter}
          onChange={(e) => setDifficultyFilter(e.target.value)}
          className="bg-background border border-borders rounded px-3 py-1.5 text-xs text-textMain"
        >
          <option value="">All Levels</option>
          <option value="beginner">Beginner</option>
          <option value="intermediate">Intermediate</option>
          <option value="advanced">Advanced</option>
        </select>
        {loading && <span className="text-xs text-primary">Loading library...</span>}
      </div>

      {error && (
        <div className="p-3 rounded bg-error/10 border border-error/40 text-error text-xs">{error}</div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Algorithm Catalog Sidebar */}
        <div className="lg:col-span-4 space-y-2 max-h-[680px] overflow-y-auto pr-1">
          {algorithms.map((alg) => {
            const active = activeAlgorithm?.algorithm_id === alg.algorithm_id;
            return (
              <button
                key={alg.algorithm_id}
                type="button"
                data-testid="algorithm-catalog-card"
                onClick={() => setSelectedId(alg.algorithm_id)}
                className={`w-full text-left p-3 rounded-lg border transition-colors ${
                  active
                    ? 'bg-primary/15 border-primary'
                    : 'bg-panels border-borders hover:border-primary/40'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-textMain">{alg.name}</span>
                  <span className="text-[10px] uppercase px-2 py-0.5 rounded bg-background border border-borders text-muted">
                    {alg.difficulty_tier}
                  </span>
                </div>
                <div className="text-[11px] text-primary mt-0.5">
                  {alg.category} · {alg.num_qubits} qubits
                </div>
                <p className="text-xs text-muted mt-1 line-clamp-2">{alg.description}</p>
              </button>
            );
          })}
          {algorithms.length === 0 && !loading && (
            <div className="p-4 text-xs text-muted bg-panels border border-borders rounded-lg">
              No algorithms match your search filter.
            </div>
          )}
        </div>

        {/* Active Algorithm Details & Step-by-Step Scrubber */}
        <div className="lg:col-span-8 space-y-4">
          {activeAlgorithm && (
            <>
              <div className="bg-panels border border-borders rounded-lg p-4 space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h3 className="text-base font-bold text-textMain">{activeAlgorithm.name}</h3>
                    <p className="text-xs text-muted">{activeAlgorithm.purpose}</p>
                  </div>
                  {onLoadIntoLab && (
                    <button
                      type="button"
                      onClick={() => onLoadIntoLab(simOutput?.algorithm || activeAlgorithm)}
                      className="px-3 py-1.5 rounded bg-primary/15 border border-primary/40 text-primary text-xs font-medium hover:bg-primary/25"
                    >
                      Open in Lab
                    </button>
                  )}
                </div>

                {activeAlgorithm.hardware_scope_note && (
                  <div className="p-2.5 rounded bg-background border border-primary/30 text-[11px] text-muted">
                    <span className="font-semibold text-primary">Hardware Scope Note: </span>
                    {activeAlgorithm.hardware_scope_note}
                  </div>
                )}

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  <div className="bg-background border border-borders rounded p-3">
                    <div className="font-semibold text-textMain mb-1">Mathematical Background</div>
                    <p className="text-muted leading-relaxed">{activeAlgorithm.mathematical_background}</p>
                  </div>
                  <div className="bg-background border border-borders rounded p-3">
                    <div className="font-semibold text-textMain mb-1">Expected Output</div>
                    <p className="text-muted leading-relaxed">{activeAlgorithm.expected_output}</p>
                  </div>
                </div>

                {/* Variational Parameters + Noise Sweep */}
                <div className="bg-background border border-borders rounded p-3 flex flex-wrap gap-4 items-center text-xs">
                  {activeAlgorithm.parameter_names.map((pname, idx) => (
                    <label key={pname} className="flex flex-col gap-1 min-w-[170px]">
                      <span className="text-muted">
                        {pname}: {(paramValues[idx] ?? 0).toFixed(2)} rad
                      </span>
                      <input
                        type="range"
                        min={0}
                        max={2 * Math.PI}
                        step={0.05}
                        value={paramValues[idx] ?? 0}
                        onChange={(e) => {
                          const next = [...paramValues];
                          next[idx] = parseFloat(e.target.value);
                          setParamValues(next);
                        }}
                        className="accent-primary"
                      />
                    </label>
                  ))}
                  <label className="flex flex-col gap-1 min-w-[160px]">
                    <span className="text-muted">Aer Noise: {(noiseRate * 100).toFixed(1)}%</span>
                    <input
                      type="range"
                      min={0}
                      max={0.2}
                      step={0.01}
                      value={noiseRate}
                      onChange={(e) => setNoiseRate(parseFloat(e.target.value))}
                      className="accent-primary"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={simLoading}
                    onClick={() => runSimulation(activeAlgorithm.algorithm_id, paramValues, noiseRate)}
                    className="px-3 py-1.5 rounded btn-primary text-xs font-semibold disabled:opacity-50"
                  >
                    {simLoading ? 'Running...' : 'Simulate Circuit'}
                  </button>
                </div>

                {/* Qiskit Source Code Preview */}
                <details className="text-xs">
                  <summary className="cursor-pointer text-primary font-medium">
                    View Generated Qiskit Source Code
                  </summary>
                  <pre className="mt-2 p-3 rounded bg-background border border-borders text-[11px] font-mono text-textMain overflow-x-auto">
                    {simOutput?.algorithm?.source_code || activeAlgorithm.source_code}
                  </pre>
                </details>

                {onPracticeChallenge && activeAlgorithm.exercise_task_ids.length > 0 && (
                  <div className="flex flex-wrap items-center gap-2 text-xs pt-1">
                    <span className="text-muted">Related Exercises:</span>
                    {activeAlgorithm.exercise_task_ids.map((tid) => (
                      <button
                        key={tid}
                        type="button"
                        onClick={() => onPracticeChallenge(tid)}
                        className="px-2.5 py-1 rounded bg-background border border-borders text-primary hover:border-primary"
                      >
                        Practice {tid}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Step-by-Step Quantum Execution Playground (Feature A3) */}
              {simOutput && (
                <div className="bg-panels border border-borders rounded-lg p-4 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h4 className="text-sm font-semibold text-textMain">
                        Step-by-Step State Scrubber
                      </h4>
                      <p className="text-[11px] text-muted">
                        Inspect gate matrix transforms, evolving probabilities, and Bloch vectors.
                      </p>
                    </div>
                    <div className="flex items-center gap-2 text-xs">
                      <button
                        type="button"
                        disabled={activeStepIdx <= 0}
                        onClick={() => setActiveStepIdx((i) => Math.max(0, i - 1))}
                        className="px-2.5 py-1 rounded bg-background border border-borders disabled:opacity-40"
                      >
                        Prev
                      </button>
                      <span className="font-mono text-muted">
                        Gate {stepList.length > 0 ? activeStepIdx + 1 : 0} / {stepList.length}
                      </span>
                      <button
                        type="button"
                        disabled={activeStepIdx >= stepList.length - 1}
                        onClick={() => setActiveStepIdx((i) => Math.min(stepList.length - 1, i + 1))}
                        className="px-2.5 py-1 rounded bg-background border border-borders disabled:opacity-40"
                      >
                        Next
                      </button>
                    </div>
                  </div>

                  {stepList.length > 1 && (
                    <input
                      type="range"
                      min={0}
                      max={stepList.length - 1}
                      value={activeStepIdx}
                      onChange={(e) => setActiveStepIdx(Number(e.target.value))}
                      className="w-full accent-primary"
                    />
                  )}

                  {typeof simOutput.simulation?.vqe_expectation_energy === 'number' && (
                    <div className="p-2.5 rounded bg-background border border-primary/40 text-xs text-primary font-semibold">
                      VQE Hamiltonian Expectation Energy &lt;H&gt;: {simOutput.simulation.vqe_expectation_energy}
                    </div>
                  )}
                  {typeof simOutput.simulation?.qaoa_cut_probability === 'number' && (
                    <div className="p-2.5 rounded bg-background border border-primary/40 text-xs text-primary font-semibold">
                      QAOA MaxCut Optimal Partition (|01&gt; + |10&gt;) Probability:{' '}
                      {(simOutput.simulation.qaoa_cut_probability * 100).toFixed(1)}%
                    </div>
                  )}

                  {currentStep && (
                    <div className="bg-background border border-borders rounded p-3 text-xs space-y-1.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-primary">
                          Step {currentStep.step}: {currentStep.gate.toUpperCase()} on qubits [{currentStep.qubits.join(', ')}]
                        </span>
                        <span className="font-mono text-textMain">{currentStep.mathematical_operation}</span>
                      </div>
                      <p className="text-muted">{currentStep.purpose}</p>
                      <p className="text-textMain">
                        State after gate: <span className="font-mono">{currentStep.state_after_summary}</span>
                      </p>
                    </div>
                  )}

                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                    <div className="bg-background border border-borders rounded p-3">
                      <Histogram
                        data={currentStep ? currentStep.probabilities : (simOutput.simulation.ideal_probabilities ?? {})}
                        title={
                          currentStep
                            ? `State Probabilities After Step ${currentStep.step} (${currentStep.gate.toUpperCase()})`
                            : 'Final Measured Probabilities'
                        }
                        fillColor="#a78bfa"
                      />
                    </div>
                    <div className="bg-background border border-borders rounded p-3 flex flex-wrap gap-2 justify-around items-center">
                      {(currentStep?.bloch_vectors || []).slice(0, 3).map((bv, idx) => (
                        <BlochSphere key={idx} qubitId={idx} theta={bv.theta} phi={bv.phi} r={bv.r} />
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
