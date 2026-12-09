export interface RawGateInput {
  name: string;
  qubits: number[];
  params?: number[];
  layer?: number;
}

export interface RawCircuitInput {
  num_qubits?: number;
  num_clbits?: number;
  gates?: RawGateInput[];
  measurements?: Array<{ qubit: number; clbit: number }>;
  metadata?: {
    framework?: string;
    task_id?: string | null;
  };
}

/** Normalize UI CircuitSchema payloads so they strictly satisfy packages/schema/models.py Circuit contract. */
export function normalizeCircuitForBackend(circuit: RawCircuitInput | null | undefined) {
  if (!circuit || typeof circuit !== 'object') {
    return null;
  }
  const numQubits = Math.max(1, Number(circuit.num_qubits ?? 1));
  const numClbits = Math.max(0, Number(circuit.num_clbits ?? numQubits));
  const gates = Array.isArray(circuit.gates)
    ? circuit.gates.map((g, idx) => ({
        name: String(g.name || 'h').toLowerCase(),
        qubits: Array.isArray(g.qubits) ? g.qubits.map(Number) : [0],
        params: Array.isArray(g.params) ? g.params.map(Number) : [],
        layer: typeof g.layer === 'number' ? g.layer : idx,
      }))
    : [];
  const measurements = Array.isArray(circuit.measurements)
    ? circuit.measurements.map((m) => ({
        qubit: Number(m.qubit),
        clbit: Number(m.clbit),
      }))
    : Array.from({ length: Math.min(numQubits, numClbits) }, (_, q) => ({ qubit: q, clbit: q }));

  return {
    num_qubits: numQubits,
    num_clbits: numClbits,
    gates,
    measurements,
    metadata: {
      framework: circuit.metadata?.framework || 'qiskit',
      task_id: circuit.metadata?.task_id ?? null,
    },
  };
}

export function normalizeBackendName(backend: string | undefined): string {
  const b = (backend || 'aer').toLowerCase();
  if (b === 'aer_simulator') {
    return 'aer';
  }
  return b;
}

export function clampMasteryPercent(score: number): number {
  if (!Number.isFinite(score)) return 0;
  return Math.max(0, Math.min(100, Math.round(score * 100)));
}
