import test from 'node:test';
import assert from 'node:assert/strict';
import {
  clampMasteryPercent,
  normalizeBackendName,
  normalizeCircuitForBackend,
} from '../../src/lib/circuitNormalize.ts';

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
