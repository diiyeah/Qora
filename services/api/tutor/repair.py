"""Execution-verified deterministic quantum circuit repair and algebraic optimization engine (Stage 2)."""

import difflib
import math
from typing import Any, Callable, Literal

import numpy as np
from qiskit.quantum_info import Operator, Statevector

from packages.schema.adaptive import (
    RepairCircuitRequest,
    RepairCircuitResponse,
    RepairVerificationCheck,
)
from packages.schema.models import Circuit, Gate, Measurement
from services.api.adaptive.curriculum import InternalTaskSpec
from services.api.adaptive.grader import circuit_without_measurements, grade_circuit_submission
from services.api.analyze.metrics import analyze_circuit
from services.api.convert.qiskit import schema_to_code
from services.api.errors import PlatformError
from services.api.simulate.runner import simulate_arbitrary_circuit
from services.api.tutor.provider import get_llm_provider

_SELF_INVERSE_GATES = frozenset({"h", "x", "y", "z", "cx", "cz", "swap", "ccx"})
_SYMMETRIC_TWO_QUBIT_GATES = frozenset({"cz", "swap"})
_INVERSE_GATE_PAIRS = {
    ("s", "sdg"),
    ("sdg", "s"),
    ("t", "tdg"),
    ("tdg", "t"),
}
_ROTATION_GATES = frozenset({"rx", "ry", "rz", "p"})


def _is_zero_angle(angle: float) -> bool:
    two_pi = 2.0 * math.pi
    mod = angle % two_pi
    return abs(mod) < 1e-7 or abs(mod - two_pi) < 1e-7


def _qubits_disjoint_between(
    gates: list[Gate],
    idx_a: int,
    idx_b: int,
    skip_indices: set[int],
) -> bool:
    touched_pair = set(gates[idx_a].qubits) | set(gates[idx_b].qubits)
    for k in range(idx_a + 1, idx_b):
        if k in skip_indices:
            continue
        if touched_pair & set(gates[k].qubits):
            return False
    return True


def _gates_match_for_cancel(g1: Gate, g2: Gate) -> bool:
    n1 = g1.name.lower()
    n2 = g2.name.lower()
    if n1 == n2 and n1 in _SELF_INVERSE_GATES:
        if n1 in _SYMMETRIC_TWO_QUBIT_GATES:
            return set(g1.qubits) == set(g2.qubits)
        return g1.qubits == g2.qubits
    return (n1, n2) in _INVERSE_GATE_PAIRS and g1.qubits == g2.qubits


def _gates_mergeable_rotation(g1: Gate, g2: Gate) -> bool:
    n1 = g1.name.lower()
    n2 = g2.name.lower()
    return n1 == n2 and n1 in _ROTATION_GATES and g1.qubits == g2.qubits and bool(g1.params) and bool(g2.params)


def _compact_layers(gates: list[Gate]) -> tuple[list[Gate], bool]:
    """Pack gates greedily left-to-right per qubit availability so redundant layer gaps collapse."""
    next_free: dict[int, int] = {}
    compacted: list[Gate] = []
    changed = False
    for g in gates:
        earliest = max((next_free.get(q, 0) for q in g.qubits), default=0)
        if earliest != g.layer:
            changed = True
        compacted.append(
            Gate(name=g.name, qubits=list(g.qubits), params=list(g.params), layer=earliest)
        )
        for q in g.qubits:
            next_free[q] = earliest + 1
    return compacted, changed


def simplify_circuit(circuit: Circuit) -> tuple[Circuit, list[str]]:
    """Apply sound algebraic quantum gate simplifications and layer compaction."""
    ordered = [g for _, g in sorted(enumerate(circuit.gates), key=lambda pair: (pair[1].layer, pair[0]))]
    rules: list[str] = []

    changed = True
    while changed:
        changed = False

        # Rule 1: Drop zero-angle rotations (theta = 0 mod 2*pi)
        filtered: list[Gate] = []
        for g in ordered:
            if g.name.lower() in _ROTATION_GATES and g.params and _is_zero_angle(g.params[0]):
                changed = True
                if "remove_identity_rotation" not in rules:
                    rules.append("remove_identity_rotation")
                continue
            filtered.append(g)
        ordered = filtered
        if changed:
            continue

        # Rule 2 & 3: Cancel adjacent inverse/self-inverse pairs or merge adjacent same-axis rotations
        skip_indices: set[int] = set()
        rebuilt: list[Gate] = []
        i = 0
        while i < len(ordered):
            if i in skip_indices:
                i += 1
                continue
            g1 = ordered[i]
            matched_j: int | None = None
            merge_j: int | None = None

            for j in range(i + 1, len(ordered)):
                if j in skip_indices:
                    continue
                if set(g1.qubits) & set(ordered[j].qubits):
                    if _qubits_disjoint_between(ordered, i, j, skip_indices):
                        if _gates_match_for_cancel(g1, ordered[j]):
                            matched_j = j
                        elif _gates_mergeable_rotation(g1, ordered[j]):
                            merge_j = j
                    break

            if matched_j is not None:
                skip_indices.add(matched_j)
                changed = True
                pair_label = f"cancel_{g1.name.lower()}_{ordered[matched_j].name.lower()}"
                if pair_label not in rules:
                    rules.append(pair_label)
                i += 1
                continue

            if merge_j is not None:
                g2 = ordered[merge_j]
                skip_indices.add(merge_j)
                changed = True
                merged_angle = round(float(g1.params[0] + g2.params[0]), 8)
                if not _is_zero_angle(merged_angle):
                    rebuilt.append(
                        Gate(name=g1.name, qubits=list(g1.qubits), params=[merged_angle], layer=g1.layer)
                    )
                merge_label = f"merge_{g1.name.lower()}_rotations"
                if merge_label not in rules:
                    rules.append(merge_label)
                i += 1
                continue

            rebuilt.append(g1)
            i += 1

        if changed:
            ordered = rebuilt

    compacted, layers_changed = _compact_layers(ordered)
    if layers_changed:
        rules.append("compact_circuit_layers")

    simplified = Circuit(
        num_qubits=circuit.num_qubits,
        num_clbits=circuit.num_clbits,
        gates=compacted,
        measurements=list(circuit.measurements),
        metadata=circuit.metadata,
    )
    return simplified, rules


def _ensure_measurements(circuit: Circuit) -> tuple[Circuit, bool]:
    if len(circuit.measurements) >= circuit.num_qubits:
        return circuit, False
    measured_qubits = {m.qubit for m in circuit.measurements}
    used_clbits = {m.clbit for m in circuit.measurements}
    new_measurements = list(circuit.measurements)
    next_clbit = 0
    for q in range(circuit.num_qubits):
        if q not in measured_qubits:
            while next_clbit in used_clbits:
                next_clbit += 1
            new_measurements.append(Measurement(qubit=q, clbit=next_clbit))
            used_clbits.add(next_clbit)
    needed_clbits = max(circuit.num_clbits, max((m.clbit + 1 for m in new_measurements), default=0))
    return (
        Circuit(
            num_qubits=circuit.num_qubits,
            num_clbits=needed_clbits,
            gates=list(circuit.gates),
            measurements=new_measurements,
            metadata=circuit.metadata,
        ),
        True,
    )


def _compute_metrics_with_depth(circuit: Circuit) -> dict[str, Any]:
    metrics = dict(analyze_circuit(circuit)["metrics"])
    metrics["qiskit_depth"] = int(circuit_without_measurements(circuit).depth())
    return metrics


def _verify_behavioral_equivalence(
    original: Circuit,
    candidate: Circuit,
    *,
    shots: int,
    seed: int,
) -> tuple[bool, float, float, list[RepairVerificationCheck]]:
    """Verify unitary/statevector equivalence AND seeded AerSimulator distribution consistency."""
    qc_orig = circuit_without_measurements(original)
    qc_cand = circuit_without_measurements(candidate)

    sv_orig = Statevector.from_instruction(qc_orig)
    sv_cand = Statevector.from_instruction(qc_cand)
    overlap = complex(np.vdot(np.asarray(sv_orig.data), np.asarray(sv_cand.data)))
    fidelity = round(float(min(1.0, max(0.0, abs(overlap) ** 2))), 6)
    unitary_equiv = bool(Operator(qc_orig).equiv(Operator(qc_cand), atol=1e-6))

    sim_orig = simulate_arbitrary_circuit(
        original, backend="aer", shots=shots, seed=seed, include_per_gate_states=False
    )
    sim_cand = simulate_arbitrary_circuit(
        candidate, backend="aer", shots=shots, seed=seed, include_per_gate_states=False
    )
    p_orig: dict[str, float] = sim_orig["ideal_probabilities"]
    p_cand: dict[str, float] = sim_cand["ideal_probabilities"]
    all_keys = set(p_orig) | set(p_cand)
    tvd = round(0.5 * sum(abs(p_orig.get(k, 0.0) - p_cand.get(k, 0.0)) for k in all_keys), 6)

    checks = [
        RepairVerificationCheck(
            check_name="statevector_fidelity",
            passed=fidelity >= 0.9999,
            detail=f"Statevector fidelity |<orig|repaired>|^2 = {fidelity:.6f}",
        ),
        RepairVerificationCheck(
            check_name="unitary_equivalence",
            passed=unitary_equiv,
            detail="Qiskit Operator.equiv check passed up to global phase." if unitary_equiv else "Unitary operator mismatch.",
        ),
        RepairVerificationCheck(
            check_name="aer_simulation_equivalence",
            passed=tvd <= 0.01,
            detail=f"AerSimulator ideal distribution TVD = {tvd:.6f} ({shots} shots executed).",
        ),
    ]
    all_ok = all(c.passed for c in checks)
    return all_ok, fidelity, tvd, checks


def _generate_task_repair_candidates(
    original: Circuit,
    task: InternalTaskSpec,
) -> list[tuple[list[str], Circuit]]:
    """Synthesize deterministic candidate repairs without reading task reference circuits."""
    candidates: list[tuple[list[str], Circuit]] = []

    base_variants: list[tuple[list[str], Circuit]] = [([], original)]
    if task.verification.require_measurement and len(original.measurements) < original.num_qubits:
        measured, added = _ensure_measurements(original)
        if added:
            base_variants.append((["add_missing_measurements"], measured))

    for base_rules, base_c in base_variants:
        if base_rules:
            candidates.append((list(base_rules), base_c))

        opt_c, opt_rules = simplify_circuit(base_c)
        if opt_rules:
            candidates.append((base_rules + opt_rules, opt_c))

        # 1. CNOT control/target swap
        if any(g.name.lower() == "cx" for g in base_c.gates) and base_c.num_qubits >= 2:
            swapped_cx = [
                Gate(
                    name=g.name,
                    qubits=[g.qubits[1], g.qubits[0]] if g.name.lower() == "cx" else list(g.qubits),
                    params=list(g.params),
                    layer=g.layer,
                )
                for g in base_c.gates
            ]
            c_cx = Circuit(
                num_qubits=base_c.num_qubits,
                num_clbits=base_c.num_clbits,
                gates=swapped_cx,
                measurements=list(base_c.measurements),
                metadata=base_c.metadata,
            )
            candidates.append((base_rules + ["swap_cnot_control_target"], c_cx))
            opt_cx, opt_cx_rules = simplify_circuit(c_cx)
            if opt_cx_rules:
                candidates.append((base_rules + ["swap_cnot_control_target"] + opt_cx_rules, opt_cx))

        # 2. Wire ordering permutation (0 <-> 1)
        if base_c.num_qubits >= 2 and base_c.gates:
            wire_swapped = [
                Gate(
                    name=g.name,
                    qubits=[1 - q if q in (0, 1) else q for q in g.qubits],
                    params=list(g.params),
                    layer=g.layer,
                )
                for g in base_c.gates
            ]
            c_wire = Circuit(
                num_qubits=base_c.num_qubits,
                num_clbits=base_c.num_clbits,
                gates=wire_swapped,
                measurements=list(base_c.measurements),
                metadata=base_c.metadata,
            )
            candidates.append((base_rules + ["permute_qubit_wires_0_1"], c_wire))

        # 3. Non-commutative gate order reversal
        if len(base_c.gates) >= 2:
            rev_gates = [
                Gate(name=g.name, qubits=list(g.qubits), params=list(g.params), layer=idx)
                for idx, g in enumerate(reversed(base_c.gates))
            ]
            c_rev = Circuit(
                num_qubits=base_c.num_qubits,
                num_clbits=base_c.num_clbits,
                gates=rev_gates,
                measurements=list(base_c.measurements),
                metadata=base_c.metadata,
            )
            candidates.append((base_rules + ["reverse_gate_order"], c_rev))

        # 4. Continuous rotation half-angle / complement repairs
        if any(g.name.lower() in _ROTATION_GATES and g.params for g in base_c.gates):
            rot_transforms: tuple[tuple[str, Callable[[float], float]], ...] = (
                ("fix_half_angle_factor_2x", lambda a: a * 2.0),
                ("fix_double_angle_factor_0.5x", lambda a: a * 0.5),
                ("invert_rotation_angle_pi_minus_theta", lambda a: math.pi - a),
            )
            for label, transform in rot_transforms:
                scaled_gates = [
                    Gate(
                        name=g.name,
                        qubits=list(g.qubits),
                        params=[transform(g.params[0])] if g.name.lower() in _ROTATION_GATES and g.params else list(g.params),
                        layer=g.layer,
                    )
                    for g in base_c.gates
                ]
                candidates.append(
                    (
                        base_rules + [label],
                        Circuit(
                            num_qubits=base_c.num_qubits,
                            num_clbits=base_c.num_clbits,
                            gates=scaled_gates,
                            measurements=list(base_c.measurements),
                            metadata=base_c.metadata,
                        ),
                    )
                )

        # 5. Missing entangling CX on 2-qubit entanglement tasks (e.g. [h(0)] -> [h(0), cx(0,1)])
        if (
            base_c.num_qubits >= 2
            and ("cx" in task.verification.required_gates or task.summary.concept_id == "entanglement")
            and not any(g.name.lower() == "cx" for g in base_c.gates)
            and any(g.name.lower() == "h" for g in base_c.gates)
        ):
            next_layer = max((g.layer for g in base_c.gates), default=0) + 1
            c_ent = Circuit(
                num_qubits=base_c.num_qubits,
                num_clbits=base_c.num_clbits,
                gates=list(base_c.gates) + [Gate(name="cx", qubits=[0, 1], params=[], layer=next_layer)],
                measurements=list(base_c.measurements),
                metadata=base_c.metadata,
            )
            candidates.append((base_rules + ["add_entangling_cx_0_1"], c_ent))

    return candidates


def _make_diff(orig_code: str, new_code: str) -> str:
    return "\n".join(
        difflib.unified_diff(
            orig_code.splitlines(),
            new_code.splitlines(),
            fromfile="original_circuit.py",
            tofile="repaired_circuit.py",
            lineterm="",
        )
    )


def repair_circuit_with_stats(
    circuit: Circuit,
    request: RepairCircuitRequest,
    *,
    task: InternalTaskSpec | None = None,
) -> tuple[RepairCircuitResponse, dict[str, int]]:
    """Propose and verify a circuit repair/optimization and return measured candidate & simulator counts."""
    stats = {"candidates_evaluated": 1, "simulator_runs": 0}
    orig_code = schema_to_code(circuit)
    metrics_before = _compute_metrics_with_depth(circuit)
    provider = get_llm_provider(use_llm=request.use_llm)

    # Path A: Task-constrained repair & verification (uses visible+hidden tests without leaking secrets)
    if task is not None:
        orig_eval = grade_circuit_submission(task, circuit)
        stats["simulator_runs"] += 1
        if orig_eval.passed:
            if request.mode in {"auto", "optimize"}:
                opt_c, opt_rules = simplify_circuit(circuit)
                if opt_rules:
                    stats["candidates_evaluated"] += 1
                    opt_eval = grade_circuit_submission(task, opt_c)
                    stats["simulator_runs"] += 1
                    metrics_after = _compute_metrics_with_depth(opt_c)
                    improved = (
                        len(opt_c.gates) < len(circuit.gates)
                        or metrics_after["qiskit_depth"] < metrics_before["qiskit_depth"]
                    )
                    if opt_eval.passed and improved:
                        eq_ok, fid, tvd, eq_checks = _verify_behavioral_equivalence(
                            circuit, opt_c, shots=request.shots, seed=request.seed
                        )
                        stats["simulator_runs"] += 2
                        if eq_ok:
                            rep_code = schema_to_code(opt_c)
                            det_text = (
                                f"Optimized valid circuit for '{task.summary.title}' using rules "
                                f"({', '.join(opt_rules)}), reducing gates {len(circuit.gates)}->{len(opt_c.gates)} "
                                f"and depth {metrics_before['qiskit_depth']}->{metrics_after['qiskit_depth']} "
                                f"while passing all task constraints and AerSimulator verification."
                            )
                            expl, prov = provider.enhance_text(
                                system_prompt="Summarize this verified quantum circuit optimization accurately without changing gate counts.",
                                user_prompt=det_text,
                                deterministic_answer=det_text,
                            )
                            return (
                                RepairCircuitResponse(
                                    verified=True,
                                    status="repaired_and_verified",
                                    mode_used="optimize",
                                    original_circuit=circuit,
                                    repaired_circuit=opt_c,
                                    original_code=orig_code,
                                    repaired_code=rep_code,
                                    code_diff=_make_diff(orig_code, rep_code),
                                    rules_applied=opt_rules,
                                    metrics_before=metrics_before,
                                    metrics_after=metrics_after,
                                    state_fidelity=fid,
                                    measurement_tvd=tvd,
                                    explanation=expl,
                                    verification_checks=eq_checks
                                    + [
                                        RepairVerificationCheck(
                                            check_name="task_constraints",
                                            passed=True,
                                            detail="All visible and hidden task constraints verified on AerSimulator.",
                                        )
                                    ],
                                    provider=prov,
                                ),
                                stats,
                            )
            return (
                RepairCircuitResponse(
                    verified=True,
                    status="already_valid",
                    mode_used="optimize" if request.mode == "optimize" else "repair",
                    original_circuit=circuit,
                    repaired_circuit=circuit,
                    original_code=orig_code,
                    repaired_code=orig_code,
                    code_diff="",
                    rules_applied=[],
                    metrics_before=metrics_before,
                    metrics_after=metrics_before,
                    state_fidelity=1.0,
                    measurement_tvd=0.0,
                    explanation=f"Circuit already passes all visible and hidden verification checks for '{task.summary.title}'.",
                    verification_checks=[
                        RepairVerificationCheck(
                            check_name="task_constraints",
                            passed=True,
                            detail="Original circuit already satisfies task requirements.",
                        )
                    ],
                    provider="deterministic",
                ),
                stats,
            )

        # Original fails task -> evaluate deterministic diagnostic candidates
        passing_candidates: list[tuple[int, int, int, list[str], Circuit, float | None, float | None]] = []
        for idx, (rules, cand) in enumerate(_generate_task_repair_candidates(circuit, task)):
            stats["candidates_evaluated"] += 1
            cand_eval = grade_circuit_submission(task, cand)
            stats["simulator_runs"] += 1
            if cand_eval.passed:
                cand_metrics = _compute_metrics_with_depth(cand)
                # Also verify live AerSimulator execution succeeds cleanly
                simulate_arbitrary_circuit(
                    cand, backend="aer", shots=request.shots, seed=request.seed, include_per_gate_states=False
                )
                stats["simulator_runs"] += 1
                passing_candidates.append(
                    (
                        len(cand.gates),
                        cand_metrics["qiskit_depth"],
                        idx,
                        rules,
                        cand,
                        cand_eval.state_fidelity,
                        cand_eval.measurement_tvd,
                    )
                )

        if passing_candidates:
            passing_candidates.sort(key=lambda item: (item[0], item[1], item[2]))
            _, _, _, best_rules, best_cand, cand_fid, cand_tvd = passing_candidates[0]
            rep_code = schema_to_code(best_cand)
            metrics_after = _compute_metrics_with_depth(best_cand)
            det_text = (
                f"Applied verified repair rules ({', '.join(best_rules)}) for '{task.summary.title}'. "
                f"Repaired circuit passes all visible and hidden task constraints on AerSimulator."
            )
            expl, prov = provider.enhance_text(
                system_prompt="Explain this verified quantum circuit repair concisely without inventing extra gates.",
                user_prompt=det_text,
                deterministic_answer=det_text,
            )
            return (
                RepairCircuitResponse(
                    verified=True,
                    status="repaired_and_verified",
                    mode_used="repair",
                    original_circuit=circuit,
                    repaired_circuit=best_cand,
                    original_code=orig_code,
                    repaired_code=rep_code,
                    code_diff=_make_diff(orig_code, rep_code),
                    rules_applied=best_rules,
                    metrics_before=metrics_before,
                    metrics_after=metrics_after,
                    state_fidelity=cand_fid,
                    measurement_tvd=cand_tvd,
                    explanation=expl,
                    verification_checks=[
                        RepairVerificationCheck(
                            check_name="task_constraints_and_hidden_tests",
                            passed=True,
                            detail="All visible and hidden task constraints passed (hidden assertions kept server-side).",
                        ),
                        RepairVerificationCheck(
                            check_name="aer_simulation",
                            passed=True,
                            detail=f"AerSimulator executed repaired circuit across {request.shots} shots.",
                        ),
                    ],
                    provider=prov,
                ),
                stats,
            )

        return (
            RepairCircuitResponse(
                verified=False,
                status="no_verified_repair_found",
                mode_used="repair",
                original_circuit=circuit,
                repaired_circuit=None,
                original_code=orig_code,
                repaired_code=None,
                code_diff="",
                rules_applied=[],
                metrics_before=metrics_before,
                metrics_after=None,
                state_fidelity=orig_eval.state_fidelity,
                measurement_tvd=orig_eval.measurement_tvd,
                explanation=(
                    f"Could not find a deterministic repair that passes all verification checks for '{task.summary.title}': "
                    f"{orig_eval.feedback}"
                ),
                verification_checks=[
                    RepairVerificationCheck(
                        check_name="task_constraints_and_hidden_tests",
                        passed=False,
                        detail="No candidate transformation satisfied all task requirements.",
                    )
                ],
                provider="deterministic",
            ),
            stats,
        )

    # Path B: General Workspace Repair / Algebraic Optimization (equivalence-verified!)
    mode_used: Literal["repair", "optimize"] = "optimize" if request.mode == "optimize" else "repair"
    working = circuit
    rules_applied: list[str] = []

    if request.mode in {"auto", "repair"} and len(working.gates) > 0 and len(working.measurements) < working.num_qubits:
        working, meas_added = _ensure_measurements(working)
        if meas_added:
            rules_applied.append("add_missing_measurements")
            stats["candidates_evaluated"] += 1

    opt_c, opt_rules = simplify_circuit(working)
    if opt_rules:
        opt_depth = _compute_metrics_with_depth(opt_c)["qiskit_depth"]
        work_depth = _compute_metrics_with_depth(working)["qiskit_depth"]
        if len(opt_c.gates) < len(working.gates) or opt_depth < work_depth:
            working = opt_c
            rules_applied.extend(opt_rules)
            stats["candidates_evaluated"] += 1
            if "add_missing_measurements" not in rules_applied:
                mode_used = "optimize"

    if not rules_applied:
        # Check AerSimulator executes cleanly even when already optimal
        simulate_arbitrary_circuit(
            circuit, backend="aer", shots=request.shots, seed=request.seed, include_per_gate_states=False
        )
        stats["simulator_runs"] += 1
        return (
            RepairCircuitResponse(
                verified=True,
                status="already_valid",
                mode_used=mode_used,
                original_circuit=circuit,
                repaired_circuit=circuit,
                original_code=orig_code,
                repaired_code=orig_code,
                code_diff="",
                rules_applied=[],
                metrics_before=metrics_before,
                metrics_after=metrics_before,
                state_fidelity=1.0,
                measurement_tvd=0.0,
                explanation="Circuit is already simplified and properly measured with no redundant pairs detected.",
                verification_checks=[
                    RepairVerificationCheck(
                        check_name="aer_simulation",
                        passed=True,
                        detail=f"Circuit verified on AerSimulator ({request.shots} shots).",
                    )
                ],
                provider="deterministic",
            ),
            stats,
        )

    eq_ok, fid, tvd, eq_checks = _verify_behavioral_equivalence(
        circuit, working, shots=request.shots, seed=request.seed
    )
    stats["simulator_runs"] += 2
    if not eq_ok:
        return (
            RepairCircuitResponse(
                verified=False,
                status="no_verified_repair_found",
                mode_used=mode_used,
                original_circuit=circuit,
                repaired_circuit=None,
                original_code=orig_code,
                repaired_code=None,
                code_diff="",
                rules_applied=[],
                metrics_before=metrics_before,
                metrics_after=None,
                state_fidelity=fid,
                measurement_tvd=tvd,
                explanation="Candidate transformation altered quantum state behavior and was rejected.",
                verification_checks=eq_checks,
                provider="deterministic",
            ),
            stats,
        )

    metrics_after = _compute_metrics_with_depth(working)
    rep_code = schema_to_code(working)
    det_text = (
        f"Applied verified transformations ({', '.join(rules_applied)}): "
        f"gates {metrics_before['total_gates']}->{metrics_after['total_gates']}, "
        f"depth {metrics_before['qiskit_depth']}->{metrics_after['qiskit_depth']}, "
        f"measurements {len(circuit.measurements)}->{len(working.measurements)}. "
        f"Behavioral equivalence confirmed (fidelity={fid:.6f}, TVD={tvd:.6f})."
    )
    expl, prov = provider.enhance_text(
        system_prompt="Summarize this verified quantum circuit repair/optimization accurately without inventing details.",
        user_prompt=det_text,
        deterministic_answer=det_text,
    )
    return (
        RepairCircuitResponse(
            verified=True,
            status="repaired_and_verified",
            mode_used=mode_used,
            original_circuit=circuit,
            repaired_circuit=working,
            original_code=orig_code,
            repaired_code=rep_code,
            code_diff=_make_diff(orig_code, rep_code),
            rules_applied=rules_applied,
            metrics_before=metrics_before,
            metrics_after=metrics_after,
            state_fidelity=fid,
            measurement_tvd=tvd,
            explanation=expl,
            verification_checks=eq_checks,
            provider=prov,
        ),
        stats,
    )


def repair_circuit(
    circuit: Circuit,
    request: RepairCircuitRequest,
    *,
    task: InternalTaskSpec | None = None,
) -> RepairCircuitResponse:
    """Propose and verify a circuit repair or optimization against behavior and/or task constraints."""
    resp, _ = repair_circuit_with_stats(circuit, request, task=task)
    return resp


def validate_circuit_presence(circuit: Circuit | None) -> Circuit:
    if circuit is None:
        raise PlatformError("syntax", "Provide either 'circuit' or valid Qiskit Python 'code' to repair.")
    return circuit
