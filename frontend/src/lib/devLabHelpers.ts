import type { CircuitSchema } from './apiClient';
import type { RepairCircuitResponse } from './adaptiveClient';

export const SUPPORTED_PALETTE_GATES = [
  'h',
  'x',
  'y',
  'z',
  's',
  'sdg',
  't',
  'tdg',
  'rx',
  'ry',
  'rz',
  'p',
  'cx',
  'cz',
  'swap',
  'ccx',
] as const;

export interface CircuitHistoryState {
  history: CircuitSchema[];
  index: number;
}

export function cloneCircuitSchema(circuit: CircuitSchema): CircuitSchema {
  return JSON.parse(JSON.stringify(circuit));
}

export function pushCircuitHistory(
  state: CircuitHistoryState,
  nextCircuit: CircuitSchema
): CircuitHistoryState {
  const truncated = state.history.slice(0, state.index + 1);
  truncated.push(cloneCircuitSchema(nextCircuit));
  return {
    history: truncated,
    index: truncated.length - 1,
  };
}

export function undoCircuitHistory(state: CircuitHistoryState): CircuitHistoryState {
  if (state.index <= 0) {
    return state;
  }
  return {
    ...state,
    index: state.index - 1,
  };
}

export function redoCircuitHistory(state: CircuitHistoryState): CircuitHistoryState {
  if (state.index >= state.history.length - 1) {
    return state;
  }
  return {
    ...state,
    index: state.index + 1,
  };
}

/** Repair safety invariant: never allow applying a repair unless verified=true and circuit exists. */
export function canApplyVerifiedRepair(
  repair: Pick<RepairCircuitResponse, 'verified' | 'repaired_circuit'> | null | undefined
): boolean {
  return Boolean(repair && repair.verified === true && repair.repaired_circuit != null);
}

/** Compute Total Variation Distance between two probability maps (0 = identical). */
export function computeDistributionTvd(
  probsA: Record<string, number> | undefined | null,
  probsB: Record<string, number> | undefined | null
): number | null {
  if (!probsA || !probsB) return null;
  const keys = new Set([...Object.keys(probsA), ...Object.keys(probsB)]);
  if (keys.size === 0) return null;
  let diff = 0;
  Array.from(keys).forEach((k) => {
    diff += Math.abs((probsA[k] ?? 0) - (probsB[k] ?? 0));
  });
  return Number((0.5 * diff).toFixed(4));
}
