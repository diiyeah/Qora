import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { fetchBackend, isBackendTimeout } from '../../src/lib/backendRequest.ts';
import {
  clampMasteryPercent,
  normalizeBackendName,
  normalizeCircuitForBackend,
} from '../../src/lib/circuitNormalize.ts';
import {
  SUPPORTED_PALETTE_GATES,
  canApplyVerifiedRepair,
  computeDistributionTvd,
  pushCircuitHistory,
  redoCircuitHistory,
  undoCircuitHistory,
} from '../../src/lib/devLabHelpers.ts';
import type { CircuitSchema } from '../../src/lib/apiClient.ts';
import type { CircuitHistoryState } from '../../src/lib/devLabHelpers.ts';

test('normalizeCircuitForBackend fills defaults, lowercases gates, and preserves measurements', () => {
  const normalized = normalizeCircuitForBackend({
    num_qubits: 2,
    gates: [
      { name: 'H', qubits: [0] },
      { name: 'CX', qubits: [0, 1] },
    ],
  });

  assert.ok(normalized);
  assert.equal(normalized.num_qubits, 2);
  assert.equal(normalized.num_clbits, 2);
  assert.deepEqual(normalized.gates, [
    { name: 'h', qubits: [0], params: [], layer: 0 },
    { name: 'cx', qubits: [0, 1], params: [], layer: 1 },
  ]);
  assert.deepEqual(normalized.measurements, [
    { qubit: 0, clbit: 0 },
    { qubit: 1, clbit: 1 },
  ]);
  assert.deepEqual(normalized.metadata, { framework: 'qiskit', task_id: null });
});

test('normalizeCircuitForBackend returns null on empty input and preserves custom params', () => {
  assert.equal(normalizeCircuitForBackend(null), null);
  const rotated = normalizeCircuitForBackend({
    num_qubits: 1,
    num_clbits: 1,
    gates: [{ name: 'RY', qubits: [0], params: [1.57], layer: 3 }],
    measurements: [{ qubit: 0, clbit: 0 }],
    metadata: { framework: 'qiskit', task_id: 'bell_1' },
  });
  assert.ok(rotated);
  assert.deepEqual(rotated.gates[0], { name: 'ry', qubits: [0], params: [1.57], layer: 3 });
  assert.equal(rotated.metadata.task_id, 'bell_1');
});

test('normalizeBackendName maps aer_simulator to aer cleanly', () => {
  assert.equal(normalizeBackendName('aer_simulator'), 'aer');
  assert.equal(normalizeBackendName('CIRQ'), 'cirq');
  assert.equal(normalizeBackendName(undefined), 'aer');
});

test('clampMasteryPercent bounds percentages cleanly between 0 and 100', () => {
  assert.equal(clampMasteryPercent(0.654), 65);
  assert.equal(clampMasteryPercent(-0.4), 0);
  assert.equal(clampMasteryPercent(1.5), 100);
});

test('SUPPORTED_PALETTE_GATES includes sdg, tdg, p, cz, ccx matching full backend schema', () => {
  for (const gate of ['sdg', 'tdg', 'p', 'cz', 'ccx'] as const) {
    assert.ok(SUPPORTED_PALETTE_GATES.includes(gate), `Missing gate ${gate}`);
  }
  assert.equal(SUPPORTED_PALETTE_GATES.length, 16);
});

test('Dev Lab undo/redo history preserves sequence and truncates forward branch on edit', () => {
  const c0: CircuitSchema = { num_qubits: 2, num_clbits: 2, gates: [], measurements: [] };
  const c1: CircuitSchema = {
    num_qubits: 2,
    num_clbits: 2,
    gates: [{ name: 'h', qubits: [0], params: [], layer: 0 }],
    measurements: [],
  };
  const c2: CircuitSchema = {
    num_qubits: 2,
    num_clbits: 2,
    gates: [
      { name: 'h', qubits: [0], params: [], layer: 0 },
      { name: 'cx', qubits: [0, 1], params: [], layer: 1 },
    ],
    measurements: [],
  };
  const cBranch: CircuitSchema = {
    num_qubits: 2,
    num_clbits: 2,
    gates: [{ name: 'x', qubits: [0], params: [], layer: 0 }],
    measurements: [],
  };

  let state: CircuitHistoryState = { history: [c0], index: 0 };
  state = pushCircuitHistory(state, c1);
  state = pushCircuitHistory(state, c2);
  assert.equal(state.index, 2);

  state = undoCircuitHistory(state);
  assert.equal(state.index, 1);
  assert.equal(state.history[state.index].gates.length, 1);

  state = redoCircuitHistory(state);
  assert.equal(state.index, 2);
  assert.equal(state.history[state.index].gates.length, 2);

  // Undo twice then branch cleanly
  state = undoCircuitHistory(undoCircuitHistory(state));
  assert.equal(state.index, 0);
  state = pushCircuitHistory(state, cBranch);
  assert.equal(state.history.length, 2);
  assert.equal(state.history[1].gates[0].name, 'x');
  assert.equal(redoCircuitHistory(state).index, 1);
});

test('canApplyVerifiedRepair rejects unverified proposals and accepts verified circuits only', () => {
  const validCircuit = { num_qubits: 1, num_clbits: 1, gates: [], measurements: [] };
  assert.equal(canApplyVerifiedRepair(null), false);
  assert.equal(canApplyVerifiedRepair({ verified: false, repaired_circuit: null }), false);
  assert.equal(canApplyVerifiedRepair({ verified: false, repaired_circuit: validCircuit }), false);
  assert.equal(canApplyVerifiedRepair({ verified: true, repaired_circuit: null }), false);
  assert.equal(canApplyVerifiedRepair({ verified: true, repaired_circuit: validCircuit }), true);
});

test('computeDistributionTvd calculates exact Total Variation Distance', () => {
  assert.equal(computeDistributionTvd({ '00': 0.5, '11': 0.5 }, { '00': 0.5, '11': 0.5 }), 0);
  assert.equal(computeDistributionTvd({ '00': 1.0 }, { '11': 1.0 }), 1);
  assert.equal(computeDistributionTvd({ '00': 0.75, '11': 0.25 }, { '00': 0.5, '11': 0.5 }), 0.25);
});

test('backend requests stop waiting when the upstream does not respond', async () => {
  const previous = process.env.QORA_BACKEND_TIMEOUT_MS;
  process.env.QORA_BACKEND_TIMEOUT_MS = '50';
  const server = createServer(() => {});
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const address = server.address();
    assert.ok(address && typeof address !== 'string');
    await assert.rejects(fetchBackend(`http://127.0.0.1:${address.port}`), isBackendTimeout);
  } finally {
    server.closeAllConnections();
    await new Promise<void>(resolve => server.close(() => resolve()));
    if (previous === undefined) delete process.env.QORA_BACKEND_TIMEOUT_MS;
    else process.env.QORA_BACKEND_TIMEOUT_MS = previous;
  }
});

test('backend requests preserve HTTP errors and their response bodies', async () => {
  const server = createServer((_request, response) => {
    response.writeHead(422, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({ error: { message: 'Invalid circuit' } }));
  });
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const address = server.address();
    assert.ok(address && typeof address !== 'string');
    const response = await fetchBackend(`http://127.0.0.1:${address.port}`);
    assert.equal(response.status, 422);
    assert.equal((await response.json()).error.message, 'Invalid circuit');
  } finally {
    server.closeAllConnections();
    await new Promise<void>(resolve => server.close(() => resolve()));
  }
});
