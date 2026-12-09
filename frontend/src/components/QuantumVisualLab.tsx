'use client';

import React, { useEffect, useState } from 'react';
import { QuantumAPI, SimulateResponse } from '@/lib/apiClient';
import { BlochSphere } from '@/components/BlochSphere';
import { Histogram } from '@/components/Charts';

export type VisualExperimentId =
  | 'superposition'
  | 'measurement'
  | 'bloch_sphere'
  | 'entanglement'
  | 'interference'
  | 'gates'
  | 'decoherence'
  | 'grover'
  | 'qft';

const EXPERIMENTS: Array<{ id: VisualExperimentId; label: string; description: string }> = [
  { id: 'superposition', label: 'Superposition', description: 'Sweep RY(theta) to vary |0> vs |1> probability amplitudes.' },
  { id: 'measurement', label: 'Measurement Collapse', description: 'Compare empirical shot variance against ideal Born probabilities.' },
  { id: 'bloch_sphere', label: 'Bloch Sphere', description: 'Explore spherical coordinates (theta, phi) on the single-qubit Bloch ball.' },
  { id: 'entanglement', label: 'Entanglement vs Product', description: 'Compare separable H(0)+H(1) vs Bell H(0)+CX(0,1) reduced purity r.' },
  { id: 'interference', label: 'Quantum Interference', description: 'Tune phase phi in H -> P(phi) -> H to flip between |0> and |1>.' },
  { id: 'gates', label: 'Gate Transforms', description: 'Inspect before/after state transformations for X, Y, Z, H, S, and T gates.' },
  { id: 'decoherence', label: 'Aer Decoherence', description: 'Apply depolarizing noise and watch Hellinger fidelity drop.' },
  { id: 'grover', label: 'Grover Amplification', description: 'Run a 2-qubit Grover search oracle + diffuser on AerSimulator.' },
  { id: 'qft', label: '3-Qubit QFT', description: 'Observe QFT transformation across periodic computational basis inputs.' },
];

interface QuantumVisualLabProps {
  initialExperimentId?: string;
  compact?: boolean;
}

export function QuantumVisualLab({ initialExperimentId, compact = false }: QuantumVisualLabProps) {
  const validInitial = EXPERIMENTS.some((e) => e.id === initialExperimentId)
    ? (initialExperimentId as VisualExperimentId)
    : 'superposition';
  const [activeId, setActiveId] = useState<VisualExperimentId>(validInitial);

  // Interactive parameters
  const [theta, setTheta] = useState<number>(Math.PI / 2);
  const [phi, setPhi] = useState<number>(0);
  const [shots, setShots] = useState<number>(1024);
  const [measurementGate, setMeasurementGate] = useState<'h' | 'ry' | 'x'>('h');
  const [entangleEnabled, setEntangleEnabled] = useState<boolean>(true);
  const [selectedGate, setSelectedGate] = useState<'x' | 'y' | 'z' | 'h' | 's' | 't'>('h');
  const [startInPlus, setStartInPlus] = useState<boolean>(false);
  const [noiseRate, setNoiseRate] = useState<number>(0.05);
  const [groverTarget, setGroverTarget] = useState<'00' | '01' | '10' | '11'>('11');
  const [qftInput, setQftInput] = useState<'000' | '001' | '101' | 'plus'>('001');

  const [simResult, setSimResult] = useState<SimulateResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (EXPERIMENTS.some((e) => e.id === initialExperimentId)) {
      setActiveId(initialExperimentId as VisualExperimentId);
    }
  }, [initialExperimentId]);

  useEffect(() => {
    let cancelled = false;
    const runSimulation = async () => {
      setLoading(true);
      setError(null);
      try {
        let circuit: {
          num_qubits: number;
          num_clbits: number;
          gates: Array<{ name: string; qubits: number[]; params: number[]; layer: number }>;
          measurements: Array<{ qubit: number; clbit: number }>;
        };
        let runShots = 1024;
        let noise: Record<string, number> | undefined;

        if (activeId === 'superposition') {
          circuit = {
            num_qubits: 1,
            num_clbits: 1,
            gates: [{ name: 'ry', qubits: [0], params: [theta], layer: 0 }],
            measurements: [{ qubit: 0, clbit: 0 }],
          };
        } else if (activeId === 'measurement') {
          runShots = shots;
          const g =
            measurementGate === 'ry'
              ? { name: 'ry', qubits: [0], params: [Math.PI / 3], layer: 0 }
              : { name: measurementGate, qubits: [0], params: [], layer: 0 };
          circuit = {
            num_qubits: 1,
            num_clbits: 1,
            gates: [g],
            measurements: [{ qubit: 0, clbit: 0 }],
          };
        } else if (activeId === 'bloch_sphere') {
          circuit = {
            num_qubits: 1,
            num_clbits: 1,
            gates: [
              { name: 'ry', qubits: [0], params: [theta], layer: 0 },
              { name: 'rz', qubits: [0], params: [phi], layer: 1 },
            ],
            measurements: [{ qubit: 0, clbit: 0 }],
          };
        } else if (activeId === 'entanglement') {
          circuit = {
            num_qubits: 2,
            num_clbits: 2,
            gates: entangleEnabled
              ? [
                  { name: 'h', qubits: [0], params: [], layer: 0 },
                  { name: 'cx', qubits: [0, 1], params: [], layer: 1 },
                ]
              : [
                  { name: 'h', qubits: [0], params: [], layer: 0 },
                  { name: 'h', qubits: [1], params: [], layer: 0 },
                ],
            measurements: [
              { qubit: 0, clbit: 0 },
              { qubit: 1, clbit: 1 },
            ],
          };
        } else if (activeId === 'interference') {
          circuit = {
            num_qubits: 1,
            num_clbits: 1,
            gates: [
              { name: 'h', qubits: [0], params: [], layer: 0 },
              { name: 'p', qubits: [0], params: [phi], layer: 1 },
              { name: 'h', qubits: [0], params: [], layer: 2 },
            ],
            measurements: [{ qubit: 0, clbit: 0 }],
          };
        } else if (activeId === 'gates') {
          const gates: Array<{ name: string; qubits: number[]; params: number[]; layer: number }> = [];
          if (startInPlus) {
            gates.push({ name: 'h', qubits: [0], params: [], layer: 0 });
          }
          gates.push({ name: selectedGate, qubits: [0], params: [], layer: gates.length });
          circuit = {
            num_qubits: 1,
            num_clbits: 1,
            gates,
            measurements: [{ qubit: 0, clbit: 0 }],
          };
        } else if (activeId === 'decoherence') {
          noise = noiseRate > 0 ? { depolarizing_1q: noiseRate, depolarizing_2q: Math.min(0.4, noiseRate * 2) } : undefined;
          circuit = {
            num_qubits: 2,
            num_clbits: 2,
            gates: [
              { name: 'h', qubits: [0], params: [], layer: 0 },
              { name: 'cx', qubits: [0, 1], params: [], layer: 1 },
            ],
            measurements: [
              { qubit: 0, clbit: 0 },
              { qubit: 1, clbit: 1 },
            ],
          };
        } else if (activeId === 'grover') {
          // 2-qubit Grover circuit for target in {'00','01','10','11'}
          const preOracleX: Array<{ name: string; qubits: number[]; params: number[]; layer: number }> = [];
          if (groverTarget[0] === '0') preOracleX.push({ name: 'x', qubits: [0], params: [], layer: 1 });
          if (groverTarget[1] === '0') preOracleX.push({ name: 'x', qubits: [1], params: [], layer: 1 });
          const gates = [
            { name: 'h', qubits: [0], params: [], layer: 0 },
            { name: 'h', qubits: [1], params: [], layer: 0 },
            ...preOracleX,
            { name: 'h', qubits: [1], params: [], layer: 2 },
            { name: 'cx', qubits: [0, 1], params: [], layer: 3 },
            { name: 'h', qubits: [1], params: [], layer: 4 },
            ...preOracleX.map((g) => ({ ...g, layer: 5 })),
            // Diffuser
            { name: 'h', qubits: [0], params: [], layer: 6 },
            { name: 'h', qubits: [1], params: [], layer: 6 },
            { name: 'x', qubits: [0], params: [], layer: 7 },
            { name: 'x', qubits: [1], params: [], layer: 7 },
            { name: 'h', qubits: [1], params: [], layer: 8 },
            { name: 'cx', qubits: [0, 1], params: [], layer: 9 },
            { name: 'h', qubits: [1], params: [], layer: 10 },
            { name: 'x', qubits: [0], params: [], layer: 11 },
            { name: 'x', qubits: [1], params: [], layer: 11 },
            { name: 'h', qubits: [0], params: [], layer: 12 },
            { name: 'h', qubits: [1], params: [], layer: 12 },
          ];
          circuit = {
            num_qubits: 2,
            num_clbits: 2,
            gates,
            measurements: [
              { qubit: 0, clbit: 0 },
              { qubit: 1, clbit: 1 },
            ],
          };
        } else {
          // 3-qubit QFT on selected basis/superposition input
          const prep: Array<{ name: string; qubits: number[]; params: number[]; layer: number }> = [];
          if (qftInput === 'plus') {
            prep.push({ name: 'h', qubits: [0], params: [], layer: 0 });
            prep.push({ name: 'h', qubits: [2], params: [], layer: 0 });
          } else {
            if (qftInput[0] === '1') prep.push({ name: 'x', qubits: [0], params: [], layer: 0 });
            if (qftInput[1] === '1') prep.push({ name: 'x', qubits: [1], params: [], layer: 0 });
            if (qftInput[2] === '1') prep.push({ name: 'x', qubits: [2], params: [], layer: 0 });
          }
          const cp = (c: number, t: number, ang: number, startLayer: number) => [
            { name: 'p', qubits: [t], params: [ang / 2], layer: startLayer },
            { name: 'cx', qubits: [c, t], params: [], layer: startLayer + 1 },
            { name: 'p', qubits: [t], params: [-ang / 2], layer: startLayer + 2 },
            { name: 'cx', qubits: [c, t], params: [], layer: startLayer + 3 },
          ];
          const gates = [
            ...prep,
            { name: 'h', qubits: [0], params: [], layer: 1 },
            ...cp(1, 0, Math.PI / 2, 2),
            ...cp(2, 0, Math.PI / 4, 6),
            { name: 'h', qubits: [1], params: [], layer: 10 },
            ...cp(2, 1, Math.PI / 2, 11),
            { name: 'h', qubits: [2], params: [], layer: 15 },
          ];
          circuit = {
            num_qubits: 3,
            num_clbits: 3,
            gates,
            measurements: [
              { qubit: 0, clbit: 0 },
              { qubit: 1, clbit: 1 },
              { qubit: 2, clbit: 2 },
            ],
          };
        }

        const res = await QuantumAPI.simulate({
          circuit,
          backend: 'aer',
          shots: runShots,
          noise,
        });
        if (!cancelled) {
          setSimResult(res);
        }
      } catch (err: unknown) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Visual simulation failed.');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    };

    runSimulation();
    return () => {
      cancelled = true;
    };
  }, [
    activeId,
    theta,
    phi,
    shots,
    measurementGate,
    entangleEnabled,
    selectedGate,
    startInPlus,
    noiseRate,
    groverTarget,
    qftInput,
  ]);

  const currentMeta = EXPERIMENTS.find((e) => e.id === activeId)!;
  const finalBlochStates: Array<{ theta: number; phi: number; r: number }> =
    simResult?.per_gate_states && simResult.per_gate_states.length > 0
      ? simResult.per_gate_states[simResult.per_gate_states.length - 1]
      : [];

  return (
    <div className="bg-panels border border-borders rounded-lg p-4 space-y-4">
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-textMain">
              Interactive Quantum Visualizations (AerSimulator)
            </h3>
            <p className="text-xs text-muted">{currentMeta.description}</p>
            <p className="text-[10px] text-muted mt-1" role="note">
              Educational output from the local Aer simulator, not a quantum device. Bloch vectors show ideal circuit states; configured noise affects sampled counts.
            </p>
          </div>
          {loading && <span className="text-xs text-primary">Simulating...</span>}
        </div>
        {!compact && (
          <div className="flex flex-wrap gap-1.5">
            {EXPERIMENTS.map((exp) => (
              <button
                key={exp.id}
                type="button"
                onClick={() => setActiveId(exp.id)}
                className={`px-2.5 py-1 rounded text-xs font-medium border transition-colors ${
                  activeId === exp.id
                    ? 'bg-primary text-background border-primary'
                    : 'bg-background text-muted border-borders hover:text-textMain'
                }`}
              >
                {exp.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Controls per visualization mode */}
      <div className="bg-background border border-borders rounded p-3 flex flex-wrap gap-4 items-center text-xs">
        {(activeId === 'superposition' || activeId === 'bloch_sphere') && (
          <label className="flex flex-col gap-1 min-w-[200px]">
            <span className="text-muted">Polar angle theta: {(theta / Math.PI).toFixed(2)} pi</span>
            <input
              type="range"
              min={0}
              max={Math.PI}
              step={0.05}
              value={theta}
              onChange={(e) => setTheta(parseFloat(e.target.value))}
              className="accent-primary"
            />
          </label>
        )}

        {(activeId === 'bloch_sphere' || activeId === 'interference') && (
          <label className="flex flex-col gap-1 min-w-[200px]">
            <span className="text-muted">Relative phase phi: {(phi / Math.PI).toFixed(2)} pi</span>
            <input
              type="range"
              min={0}
              max={2 * Math.PI}
              step={0.05}
              value={phi}
              onChange={(e) => setPhi(parseFloat(e.target.value))}
              className="accent-primary"
            />
          </label>
        )}

        {activeId === 'measurement' && (
          <>
            <label className="flex items-center gap-2">
              <span className="text-muted">Shots:</span>
              <select
                value={shots}
                onChange={(e) => setShots(Number(e.target.value))}
                className="bg-panels border border-borders rounded px-2 py-1 text-textMain"
              >
                <option value={32}>32</option>
                <option value={128}>128</option>
                <option value={1024}>1024</option>
                <option value={4096}>4096</option>
              </select>
            </label>
            <label className="flex items-center gap-2">
              <span className="text-muted">Gate:</span>
              <select
                value={measurementGate}
                onChange={(e) => setMeasurementGate(e.target.value as 'h' | 'ry' | 'x')}
                className="bg-panels border border-borders rounded px-2 py-1 text-textMain"
              >
                <option value="h">H (50/50)</option>
                <option value="ry">RY(pi/3) (75/25)</option>
                <option value="x">X (0/100)</option>
              </select>
            </label>
          </>
        )}

        {activeId === 'entanglement' && (
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setEntangleEnabled(true)}
              className={`px-3 py-1 rounded border ${
                entangleEnabled ? 'bg-primary text-background border-primary' : 'bg-panels border-borders text-muted'
              }`}
            >
              Bell Entangled (H + CX)
            </button>
            <button
              type="button"
              onClick={() => setEntangleEnabled(false)}
              className={`px-3 py-1 rounded border ${
                !entangleEnabled ? 'bg-primary text-background border-primary' : 'bg-panels border-borders text-muted'
              }`}
            >
              Separable Product (H + H)
            </button>
          </div>
        )}

        {activeId === 'gates' && (
          <>
            <label className="flex items-center gap-2">
              <span className="text-muted">Gate:</span>
              <select
                value={selectedGate}
                onChange={(e) => setSelectedGate(e.target.value as 'x' | 'y' | 'z' | 'h' | 's' | 't')}
                className="bg-panels border border-borders rounded px-2 py-1 text-textMain"
              >
                <option value="x">Pauli-X</option>
                <option value="y">Pauli-Y</option>
                <option value="z">Pauli-Z</option>
                <option value="h">Hadamard (H)</option>
                <option value="s">Phase (S)</option>
                <option value="t">pi/8 (T)</option>
              </select>
            </label>
            <label className="flex items-center gap-1.5 cursor-pointer text-muted">
              <input
                type="checkbox"
                checked={startInPlus}
                onChange={(e) => setStartInPlus(e.target.checked)}
                className="accent-primary"
              />
              Initialize in |+&gt; (apply H first)
            </label>
          </>
        )}

        {activeId === 'decoherence' && (
          <label className="flex flex-col gap-1 min-w-[240px]">
            <span className="text-muted">Depolarizing error p: {(noiseRate * 100).toFixed(1)}%</span>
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
        )}

        {activeId === 'grover' && (
          <label className="flex items-center gap-2">
            <span className="text-muted">Marked Target State:</span>
            <select
              value={groverTarget}
              onChange={(e) => setGroverTarget(e.target.value as '00' | '01' | '10' | '11')}
              className="bg-panels border border-borders rounded px-2 py-1 text-textMain"
            >
              <option value="00">|00&gt;</option>
              <option value="01">|01&gt;</option>
              <option value="10">|10&gt;</option>
              <option value="11">|11&gt;</option>
            </select>
          </label>
        )}

        {activeId === 'qft' && (
          <label className="flex items-center gap-2">
            <span className="text-muted">Input Quantum State:</span>
            <select
              value={qftInput}
              onChange={(e) => setQftInput(e.target.value as '000' | '001' | '101' | 'plus')}
              className="bg-panels border border-borders rounded px-2 py-1 text-textMain"
            >
              <option value="000">|000&gt; (uniform QFT)</option>
              <option value="001">|001&gt; (phase-encoded)</option>
              <option value="101">|101&gt;</option>
              <option value="plus">|+0+&gt; (superposed input)</option>
            </select>
          </label>
        )}
      </div>

      {error && (
        <div className="p-2.5 rounded bg-error/10 border border-error/40 text-error text-xs">{error}</div>
      )}

      {simResult && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="bg-background border border-borders rounded p-3">
            <Histogram
              data={simResult.counts}
              title={`Measured Counts (${simResult.backend_info?.shots ?? 1024} shots)`}
              fillColor="#38bdf8"
            />
            <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-muted">
              {Object.entries(simResult.ideal_probabilities ?? simResult.probabilities)
                .sort(([a], [b]) => a.localeCompare(b))
                .map(([basis, prob]) => (
                  <span key={basis} className="px-2 py-0.5 rounded bg-panels border border-borders">
                    |{basis}&gt;: {(prob * 100).toFixed(1)}%
                  </span>
                ))}
              {typeof simResult.noise_analysis?.hellinger_fidelity === 'number' && (
                <span className="px-2 py-0.5 rounded bg-primary/15 border border-primary/40 text-primary">
                  Fidelity: {(simResult.noise_analysis.hellinger_fidelity * 100).toFixed(1)}%
                </span>
              )}
            </div>
          </div>

          <div className="bg-background border border-borders rounded p-3 flex flex-wrap gap-3 justify-around items-center">
            {finalBlochStates.length > 0 ? (
              finalBlochStates.map((vec, qIdx) => (
                <BlochSphere key={qIdx} qubitId={qIdx} theta={vec.theta} phi={vec.phi} r={vec.r} />
              ))
            ) : (
              <div className="text-xs text-muted">Bloch state preview unavailable for this circuit.</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
