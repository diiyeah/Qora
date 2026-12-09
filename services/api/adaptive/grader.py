"""Deterministic quantum circuit, code, and assessment grader with visible and hidden test cases."""

import math
from typing import Any, Literal, Mapping

import numpy as np
from pydantic import ValidationError
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector, partial_trace

from packages.schema.adaptive import EvaluationFeedback, SubmitAttemptRequest, TestCaseResult
from packages.schema.models import Circuit, Gate
from services.api.adaptive.curriculum import InternalTaskSpec, TestCaseSpec
from services.api.analyze.metrics import analyze_circuit
from services.api.convert.qiskit import schema_to_qiskit
from services.api.errors import PlatformError
from services.api.sandbox.execute import execute_sandboxed_code


def _wire_dict_to_qiskit_vector(
    wire_amplitudes: Mapping[str, complex],
    num_qubits: int,
) -> np.ndarray[Any, np.dtype[np.complex128]]:
    """Convert Qora wire-ordered amplitudes (q0 on left) to Qiskit little-endian Statevector array."""
    vec: np.ndarray[Any, np.dtype[np.complex128]] = np.zeros(2**num_qubits, dtype=np.complex128)
    for wire_bits, amp in wire_amplitudes.items():
        if len(wire_bits) != num_qubits:
            raise ValueError(f"Expected {num_qubits}-bit key, got '{wire_bits}'")
        qiskit_index = int(wire_bits[::-1], 2)
        vec[qiskit_index] = amp
    return vec


def _qiskit_probs_to_wire_dict(
    probs: np.ndarray[Any, np.dtype[np.float64]],
    num_qubits: int,
) -> dict[str, float]:
    """Convert Qiskit Statevector probabilities to Qora wire-ordered probabilities (q0 on left)."""
    out: dict[str, float] = {}
    for idx, p in enumerate(probs):
        p_val = float(p)
        if p_val > 1e-12:
            qiskit_bits = format(idx, f"0{num_qubits}b")
            wire_bits = qiskit_bits[::-1]
            out[wire_bits] = p_val
    return out


def circuit_without_measurements(
    circuit: Circuit,
    *,
    prepend_gates: tuple[Gate, ...] = (),
) -> QuantumCircuit:
    combined_gates = list(prepend_gates) + list(circuit.gates)
    # Re-index layers sequentially when prepending hidden initial state prep
    if prepend_gates:
        offset = max((g.layer for g in prepend_gates), default=0) + 1
        combined_gates = list(prepend_gates) + [
            Gate(name=g.name, qubits=list(g.qubits), params=list(g.params), layer=g.layer + offset)
            for g in circuit.gates
        ]
    unmeasured = Circuit(
        num_qubits=circuit.num_qubits,
        num_clbits=0,
        gates=combined_gates,
        measurements=[],
        metadata=circuit.metadata,
    )
    return schema_to_qiskit(unmeasured)


def _run_test_case(
    tc: TestCaseSpec,
    circuit: Circuit,
) -> tuple[TestCaseResult, float | None, float | None]:
    """Evaluate a single visible or hidden test case deterministically without leaking hidden expectations."""
    qc = circuit_without_measurements(circuit, prepend_gates=tc.initial_gates)
    sv = Statevector.from_instruction(qc)
    actual_data = np.asarray(sv.data, dtype=np.complex128)
    actual_probs = _qiskit_probs_to_wire_dict(
        np.asarray(sv.probabilities(), dtype=np.float64),
        circuit.num_qubits,
    )

    fidelity: float | None = None
    tvd: float | None = None
    passed = True
    details: list[str] = []

    if tc.target_state_wire is not None:
        target_vec = _wire_dict_to_qiskit_vector(tc.target_state_wire, circuit.num_qubits)
        overlap = complex(np.vdot(target_vec, actual_data))
        fidelity = float(min(1.0, max(0.0, abs(overlap) ** 2)))
        fid_ok = fidelity >= tc.min_fidelity
        passed = passed and fid_ok
        if tc.visibility == "visible":
            details.append(f"State fidelity {fidelity:.4f} (min {tc.min_fidelity:.2f})")

    if tc.target_probs_wire is not None:
        all_keys = set(tc.target_probs_wire.keys()) | set(actual_probs.keys())
        tvd = float(
            round(
                0.5 * sum(abs(tc.target_probs_wire.get(k, 0.0) - actual_probs.get(k, 0.0)) for k in all_keys),
                6,
            )
        )
        tvd_ok = tvd <= tc.max_tvd
        passed = passed and tvd_ok
        if tc.visibility == "visible":
            details.append(f"Distribution TVD {tvd:.4f} (max {tc.max_tvd:.2f})")

    if tc.require_entangled and circuit.num_qubits >= 2:
        rho0 = partial_trace(sv, list(range(1, circuit.num_qubits)))
        purity = float(np.real(np.trace(np.asarray(rho0.data) @ np.asarray(rho0.data))))
        ent_ok = purity <= 0.65
        passed = passed and ent_ok
        if tc.visibility == "visible":
            details.append(f"Reduced qubit purity {purity:.3f}")

    if tc.visibility == "hidden":
        msg = "Passed hidden verification test." if passed else "Failed hidden verification test."
    else:
        msg = "; ".join(details) if details else ("Passed." if passed else "Failed.")

    return (
        TestCaseResult(
            case_id=tc.case_id,
            name=tc.name if tc.visibility == "visible" else f"Hidden Test ({tc.case_id})",
            visibility=tc.visibility,
            passed=passed,
            detail=msg,
        ),
        fidelity,
        tvd,
    )


def grade_circuit_submission(
    task: InternalTaskSpec,
    circuit: Circuit,
    *,
    submission_type: Literal["circuit", "code"] = "circuit",
) -> EvaluationFeedback:
    """Evaluate a submitted Circuit against structural constraints, visible tests, and hidden tests."""
    spec = task.verification
    metrics_data = analyze_circuit(circuit)["metrics"]
    checks: list[dict[str, Any]] = []
    test_results: list[TestCaseResult] = []
    gate_names = {g.name.lower() for g in circuit.gates}

    if spec.num_qubits is not None and circuit.num_qubits != spec.num_qubits:
        checks.append(
            {
                "name": "qubit_count",
                "passed": False,
                "detail": f"Expected {spec.num_qubits} qubit(s), got {circuit.num_qubits}.",
            }
        )
        return EvaluationFeedback(
            passed=False,
            score=0.0,
            max_score=task.summary.max_score,
            earned_points=0.0,
            submission_type=submission_type,
            feedback=f"Circuit must use {spec.num_qubits} qubit(s), but received {circuit.num_qubits}.",
            circuit_metrics=metrics_data,
            checks=checks,
            compiled_circuit=circuit if submission_type == "code" else None,
            suggested_improvement=f"Initialize QuantumCircuit({spec.num_qubits}, {spec.num_qubits}).",
        )

    if spec.num_qubits is not None:
        checks.append({"name": "qubit_count", "passed": True, "detail": f"{circuit.num_qubits} qubit(s) matched."})

    structural_ok = True
    if spec.require_measurement:
        measured_qubits = {m.qubit for m in circuit.measurements}
        meas_ok = len(measured_qubits) >= circuit.num_qubits
        checks.append(
            {
                "name": "measurements",
                "passed": meas_ok,
                "detail": "All qubits measured." if meas_ok else "Measure every qubit into a classical bit.",
            }
        )
        structural_ok = structural_ok and meas_ok

    for req_gate in spec.required_gates:
        has_gate = req_gate in gate_names
        checks.append(
            {
                "name": f"required_gate:{req_gate}",
                "passed": has_gate,
                "detail": f"Used required gate '{req_gate}'." if has_gate else f"Missing required gate '{req_gate}'.",
            }
        )
        structural_ok = structural_ok and has_gate

    for bad_gate in spec.forbidden_gates:
        absent = bad_gate not in gate_names
        checks.append(
            {
                "name": f"forbidden_gate:{bad_gate}",
                "passed": absent,
                "detail": f"Avoided forbidden gate '{bad_gate}'." if absent else f"Gate '{bad_gate}' is not permitted in this challenge.",
            }
        )
        structural_ok = structural_ok and absent

    if spec.min_gates is not None:
        min_ok = len(circuit.gates) >= spec.min_gates
        checks.append(
            {
                "name": "min_gates",
                "passed": min_ok,
                "detail": f"Gate count {len(circuit.gates)} >= {spec.min_gates}.",
            }
        )
        structural_ok = structural_ok and min_ok

    if spec.max_gates is not None:
        max_ok = len(circuit.gates) <= spec.max_gates
        checks.append(
            {
                "name": "max_gates",
                "passed": max_ok,
                "detail": f"Gate count {len(circuit.gates)} <= {spec.max_gates}." if max_ok else f"Too many gates ({len(circuit.gates)} > {spec.max_gates}).",
            }
        )
        structural_ok = structural_ok and max_ok

    if spec.max_cnots is not None:
        cnot_count = int(metrics_data["cnot_count"])
        cnot_ok = cnot_count <= spec.max_cnots
        checks.append(
            {
                "name": "max_cnots",
                "passed": cnot_ok,
                "detail": f"CNOT count {cnot_count} <= {spec.max_cnots}." if cnot_ok else f"Too many CNOTs ({cnot_count} > {spec.max_cnots}).",
            }
        )
        structural_ok = structural_ok and cnot_ok

    qc = circuit_without_measurements(circuit)
    qiskit_depth = int(qc.depth())
    metrics_data["qiskit_depth"] = qiskit_depth
    if spec.max_depth is not None:
        depth_ok = qiskit_depth <= spec.max_depth
        checks.append(
            {
                "name": "max_depth",
                "passed": depth_ok,
                "detail": f"Circuit depth {qiskit_depth} <= {spec.max_depth}." if depth_ok else f"Circuit depth too high ({qiskit_depth} > {spec.max_depth}).",
            }
        )
        structural_ok = structural_ok and depth_ok

    sv = Statevector.from_instruction(qc)
    actual_data = np.asarray(sv.data, dtype=np.complex128)
    actual_probs = _qiskit_probs_to_wire_dict(
        np.asarray(sv.probabilities(), dtype=np.float64),
        circuit.num_qubits,
    )

    state_fidelity: float | None = None
    measurement_tvd: float | None = None
    quantum_ok = True

    if spec.target_state_wire is not None:
        target_vec = _wire_dict_to_qiskit_vector(spec.target_state_wire, circuit.num_qubits)
        overlap = complex(np.vdot(target_vec, actual_data))
        state_fidelity = float(min(1.0, max(0.0, abs(overlap) ** 2)))
        fidelity_ok = state_fidelity >= 0.99
        checks.append(
            {
                "name": "state_fidelity",
                "passed": fidelity_ok,
                "detail": f"State fidelity = {state_fidelity:.4f} (required >= 0.9900).",
            }
        )
        quantum_ok = quantum_ok and fidelity_ok

    if spec.target_probs_wire is not None:
        all_keys = set(spec.target_probs_wire.keys()) | set(actual_probs.keys())
        tvd = 0.5 * sum(
            abs(spec.target_probs_wire.get(k, 0.0) - actual_probs.get(k, 0.0))
            for k in all_keys
        )
        measurement_tvd = float(round(tvd, 6))
        prob_ok = tvd <= 0.02
        checks.append(
            {
                "name": "measurement_distribution",
                "passed": prob_ok,
                "detail": f"Distribution TVD = {measurement_tvd:.4f} (required <= 0.0200).",
            }
        )
        quantum_ok = quantum_ok and prob_ok

    # Execute visible and hidden test cases (if present)
    all_tests_ok = True
    for tc in spec.test_cases:
        tc_res, tc_fid, tc_tvd = _run_test_case(tc, circuit)
        test_results.append(tc_res)
        all_tests_ok = all_tests_ok and tc_res.passed
        if state_fidelity is None and tc_fid is not None:
            state_fidelity = tc_fid
        if measurement_tvd is None and tc_tvd is not None:
            measurement_tvd = tc_tvd

    passed = structural_ok and quantum_ok and all_tests_ok

    if passed:
        score = 1.0
        feedback = f"Passed! {spec.solution_explanation}"
        suggested_improvement = None
    else:
        passed_checks = sum(1 for c in checks if c["passed"]) + sum(1 for t in test_results if t.passed)
        total_checks = max(1, len(checks) + len(test_results))
        check_ratio = passed_checks / total_checks
        quantum_signal = (
            state_fidelity
            if state_fidelity is not None
            else (max(0.0, 1.0 - measurement_tvd) if measurement_tvd is not None else check_ratio)
        )
        score = round(min(0.45, 0.25 * check_ratio + 0.20 * quantum_signal), 4)
        failed_details = [str(c["detail"]) for c in checks if not c["passed"]]
        failed_tests = [f"{t.name}: {t.detail}" for t in test_results if not t.passed]
        feedback = "Not quite yet: " + " ".join(failed_details + failed_tests)
        suggested_improvement = (
            "Request a progressive hint or inspect gate order and measurement wiring."
        )

    earned_points = round(score * task.summary.max_score, 2)
    return EvaluationFeedback(
        passed=passed,
        score=score,
        max_score=task.summary.max_score,
        earned_points=earned_points,
        submission_type=submission_type,
        feedback=feedback,
        state_fidelity=round(state_fidelity, 6) if state_fidelity is not None else None,
        measurement_tvd=measurement_tvd,
        circuit_metrics=metrics_data,
        checks=checks,
        test_results=test_results,
        compiled_circuit=circuit if submission_type == "code" else None,
        suggested_improvement=suggested_improvement,
    )


def compile_code_to_circuit(code: str, task_id: str | None = None) -> Circuit:
    """Execute Qiskit code inside the isolated sandbox and validate the resulting Circuit contract."""
    raw = execute_sandboxed_code(code)
    gates_raw = raw.get("gates", [])
    normalized_gates = []
    for idx, gate in enumerate(gates_raw):
        normalized_gates.append(
            {
                "name": str(gate["name"]).lower(),
                "qubits": list(gate["qubits"]),
                "params": [float(p) for p in gate.get("params", [])],
                "layer": int(gate.get("layer", idx)),
            }
        )
    payload = {
        "num_qubits": raw["num_qubits"],
        "num_clbits": raw["num_clbits"],
        "gates": normalized_gates,
        "measurements": raw.get("measurements", []),
        "metadata": {"framework": "qiskit", "task_id": task_id},
    }
    try:
        return Circuit.model_validate(payload)
    except ValidationError as exc:
        raise PlatformError(
            "invalid_gate",
            f"Generated circuit uses an unsupported gate or invalid structure: {exc.errors()[0]['msg']}",
        ) from None


def evaluate_attempt_submission(
    task: InternalTaskSpec,
    request: SubmitAttemptRequest,
) -> tuple[EvaluationFeedback, Circuit | None]:
    """Grade circuit, sandboxed Python code, or conceptual/replay assessment submissions."""
    inferred_type: Literal["circuit", "code", "assessment"] = (
        request.submission_type
        if request.submission_type is not None
        else (
            "code"
            if request.code is not None
            else ("circuit" if request.circuit is not None else "assessment")
        )
    )

    if inferred_type == "code":
        if request.code is None or not request.code.strip():
            raise PlatformError("syntax", "Python Qiskit 'code' is required for code submissions.")
        compiled = compile_code_to_circuit(request.code, task_id=task.summary.task_id)
        return grade_circuit_submission(task, compiled, submission_type="code"), compiled

    if inferred_type == "circuit":
        if request.circuit is not None:
            return grade_circuit_submission(task, request.circuit, submission_type="circuit"), request.circuit
        if request.passed is None:
            raise PlatformError(
                "syntax",
                "A 'circuit' payload (or explicit 'passed' outcome for replay) is required for circuit submissions.",
            )

    if task.summary.task_type == "assessment" and request.selected_option is not None:
        correct_idx = task.verification.correct_option_index
        if correct_idx is None:
            raise PlatformError("backend_unavailable", "Task is missing answer key.")
        if request.selected_option >= len(task.summary.assessment_options):
            raise PlatformError("syntax", "selected_option is out of range for this task.")
        passed = request.selected_option == correct_idx
        score = 1.0 if passed else 0.0
        feedback = (
            f"Correct! {task.verification.solution_explanation}"
            if passed
            else "Incorrect choice. Review the misconception diagnosis or request a hint."
        )
        return (
            EvaluationFeedback(
                passed=passed,
                score=score,
                max_score=task.summary.max_score,
                earned_points=round(score * task.summary.max_score, 2),
                submission_type="assessment",
                feedback=feedback,
                checks=[{"name": "option_check", "passed": passed, "detail": feedback}],
                test_results=[
                    TestCaseResult(
                        case_id="vis_mcq",
                        name="Answer Key Check",
                        visibility="visible",
                        passed=passed,
                        detail="Selected option matches expected answer." if passed else "Incorrect option.",
                    )
                ],
                suggested_improvement=None if passed else "Request Hint Level 1 to narrow down the underlying concept.",
            ),
            None,
        )

    if request.passed is None and request.score is None:
        raise PlatformError(
            "syntax",
            "Provide 'circuit', 'code', 'selected_option', or 'passed'/'score' to submit an attempt.",
        )

    score_val = (
        float(request.score)
        if request.score is not None
        else (1.0 if request.passed else 0.0)
    )
    if not math.isfinite(score_val):
        raise PlatformError("syntax", "Score must be finite.")
    passed_val = request.passed if request.passed is not None else (score_val >= 0.65)
    feedback = (
        f"Recorded pass (score={score_val:.2f})."
        if passed_val
        else f"Recorded failed attempt (score={score_val:.2f})."
    )
    return (
        EvaluationFeedback(
            passed=passed_val,
            score=round(score_val, 4),
            max_score=task.summary.max_score,
            earned_points=round(score_val * task.summary.max_score, 2),
            submission_type=inferred_type,
            feedback=feedback,
            checks=[{"name": "explicit_outcome", "passed": passed_val, "detail": feedback}],
        ),
        None,
    )
