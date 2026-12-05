"""Execution-grounded quantum misconception detection engine (Phase 3 Feature 3)."""

from dataclasses import dataclass
from typing import Any
import uuid

import numpy as np
from qiskit.quantum_info import Statevector, partial_trace

from packages.schema.adaptive import EvaluationFeedback, MisconceptionDiagnosis
from packages.schema.models import Circuit, Gate
from services.api.adaptive.curriculum import InternalTaskSpec
from services.api.adaptive.grader import (
    circuit_without_measurements,
    grade_circuit_submission,
)


@dataclass(frozen=True)
class MisconceptionTemplate:
    code: str
    concept_id: str
    title: str
    description: str
    corrective_explanation: str
    recommended_action: str
    recommended_task_id: str


MISCONCEPTION_CATALOG: dict[str, MisconceptionTemplate] = {
    "superposition_as_classical_state": MisconceptionTemplate(
        code="superposition_as_classical_state",
        concept_id="superposition",
        title="Treating Superposition as a Classical Basis State",
        description="Preparing or treating a qubit in a deterministic computational basis state (|0> or |1>) instead of a coherent superposition.",
        corrective_explanation=(
            "A Hadamard gate places a qubit into |+> = (|0> + |1>)/sqrt(2), a coherent linear combination "
            "with nonzero amplitudes on both |0> and |1>, not an unknown classical 0 or 1."
        ),
        recommended_action="Practice applying H to |0> and observe the 50/50 measurement distribution and Bloch X-axis state.",
        recommended_task_id="task_hadamard_plus",
    ),
    "measurement_determinism_fallacy": MisconceptionTemplate(
        code="measurement_determinism_fallacy",
        concept_id="quantum_measurement",
        title="Assuming Deterministic Measurement or Omitting Readout",
        description="Omitting measurement operations or expecting superposition measurements to yield a fixed guaranteed outcome.",
        corrective_explanation=(
            "Quantum measurement projects a superposition onto a classical bit probabilistically according to |alpha|^2 and |beta|^2, "
            "and circuits must explicitly measure qubits into classical bits to record outcomes."
        ),
        recommended_action="Complete the superposition measurement exercise and verify explicit qubit-to-clbit readout.",
        recommended_task_id="task_measure_superposition_code",
    ),
    "missing_entanglement_product_state": MisconceptionTemplate(
        code="missing_entanglement_product_state",
        concept_id="entanglement",
        title="Unentangled Product State / Independence Assumption",
        description="Building separable single-qubit superpositions without active two-qubit entanglement, leaving qubit reduced states pure.",
        corrective_explanation=(
            "Applying H to individual qubits without an active controlled gate (such as CX with a superposed control) "
            "produces a separable product state (purity 1.0) rather than correlated entangled outcomes."
        ),
        recommended_action="Build the |Phi+> Bell state with H(0) followed by CX(0, 1) and inspect reduced Bloch purity r=0.",
        recommended_task_id="task_bell_phi_plus",
    ),
    "cnot_control_target_reversal": MisconceptionTemplate(
        code="cnot_control_target_reversal",
        concept_id="quantum_gates",
        title="CNOT Control and Target Qubit Reversal",
        description="Swapping the control and target wire roles in a CX gate, preventing the intended conditional flip.",
        corrective_explanation=(
            "In CX(control, target), the first qubit controls whether Pauli-X acts on the second qubit. "
            "Reversing CX(a, b) to CX(b, a) leaves the intended target unchanged when the second wire is |0>."
        ),
        recommended_action="Practice explicit CX control/target wiring with the Controlled-NOT target flip task.",
        recommended_task_id="task_cnot_control_flip",
    ),
    "gate_order_noncommutativity": MisconceptionTemplate(
        code="gate_order_noncommutativity",
        concept_id="quantum_circuits",
        title="Misunderstanding Non-Commutative Gate Order",
        description="Using the right gates in the wrong execution sequence because quantum gates generally do not commute.",
        corrective_explanation=(
            "Circuit layers execute left-to-right; for example, CX(0, 1) followed by H(0) leaves q[1] unflipped, "
            "whereas H(0) followed by CX(0, 1) creates entanglement."
        ),
        recommended_action="Debug the Bell circuit gate sequence to practice left-to-right non-commutative execution.",
        recommended_task_id="task_debug_cnot_order",
    ),
    "phase_interference_misunderstanding": MisconceptionTemplate(
        code="phase_interference_misunderstanding",
        concept_id="quantum_interference",
        title="Ignoring Relative Phase & Interference Effects",
        description="Matching Z-basis probabilities while flipping or omitting relative phases, or bypassing interference with bit flips.",
        corrective_explanation=(
            "Relative phases (like -1 in |-> or |Psi->) do not change single-step Z-basis counts directly, "
            "but they reverse constructive/destructive interference after a subsequent Hadamard gate."
        ),
        recommended_action="Construct the H-Z-H interference gate sequence and review relative vs global phase.",
        recommended_task_id="task_z_phase_interference",
    ),
    "basis_wire_ordering_confusion": MisconceptionTemplate(
        code="basis_wire_ordering_confusion",
        concept_id="qubits_and_states",
        title="Qubit Wire Indexing & Endianness Confusion",
        description="Addressing the wrong qubit wire index (e.g., q[1] instead of q[0]) or misreading left-to-right bitstrings.",
        corrective_explanation=(
            "Qubit 0 is wire q[0] (the leftmost bit in Qora's readout strings). Applying X to q[1] produces '01', "
            "whereas applying X to q[0] produces '10'."
        ),
        recommended_action="Review wire ordering and verify single-qubit basis preparation on q[0].",
        recommended_task_id="task_basis_measurement_quiz",
    ),
    "unoptimized_redundant_gates": MisconceptionTemplate(
        code="unoptimized_redundant_gates",
        concept_id="circuit_optimization",
        title="Leaving Redundant Self-Inverse Gates Unsimplified",
        description="Producing the correct quantum state while leaving self-inverse gate pairs (H*H, X*X) or excess CNOTs.",
        corrective_explanation=(
            "Gates like H, X, Z, and CX are self-inverse (U^2 = I). Adjacent redundant gates increase circuit depth "
            "and noise sensitivity without changing the ideal unitary."
        ),
        recommended_action="Compress redundant Clifford pairs in the Bell optimization exercise.",
        recommended_task_id="task_optimize_redundant_bell",
    ),
}


def _clone_with_gates(circuit: Circuit, new_gates: list[Gate]) -> Circuit:
    return Circuit(
        num_qubits=circuit.num_qubits,
        num_clbits=circuit.num_clbits,
        gates=new_gates,
        measurements=circuit.measurements,
        metadata=circuit.metadata,
    )


def _counterfactual_passes(task: InternalTaskSpec, candidate: Circuit) -> bool:
    try:
        return grade_circuit_submission(task, candidate).passed
    except Exception:
        return False


def _build_diagnosis(
    code: str,
    *,
    confidence: float,
    evidence: dict[str, Any],
    learner_id: str | None,
    attempt_id: str | None,
    task_id: str | None,
    detected_at: str | None,
) -> MisconceptionDiagnosis:
    tpl = MISCONCEPTION_CATALOG[code]
    return MisconceptionDiagnosis(
        misconception_id=f"mis_{uuid.uuid4().hex[:12]}",
        learner_id=learner_id,
        attempt_id=attempt_id,
        task_id=task_id,
        concept_id=tpl.concept_id,
        misconception_code=tpl.code,
        title=tpl.title,
        description=tpl.description,
        confidence=round(min(1.0, max(0.0, confidence)), 3),
        evidence=evidence,
        corrective_explanation=tpl.corrective_explanation,
        recommended_action=tpl.recommended_action,
        recommended_task_id=tpl.recommended_task_id,
        resolved=False,
        detected_at=detected_at,
    )


def detect_misconceptions(
    *,
    task: InternalTaskSpec,
    evaluation: EvaluationFeedback,
    circuit: Circuit | None = None,
    selected_option: int | None = None,
    learner_id: str | None = None,
    attempt_id: str | None = None,
    detected_at: str | None = None,
) -> list[MisconceptionDiagnosis]:
    """Identify specific quantum misconceptions via counterfactual circuit/statevector checks and distractor analysis."""
    if evaluation.passed:
        return []

    task_id = task.summary.task_id
    spec = task.verification

    # 1. Assessment distractor mapping
    if selected_option is not None and spec.distractor_misconceptions:
        for opt_idx, code in spec.distractor_misconceptions:
            if opt_idx == selected_option and code in MISCONCEPTION_CATALOG:
                return [
                    _build_diagnosis(
                        code,
                        confidence=0.92,
                        evidence={"selected_option": selected_option, "task_id": task_id},
                        learner_id=learner_id,
                        attempt_id=attempt_id,
                        task_id=task_id,
                        detected_at=detected_at,
                    )
                ]
        # Fallback concept-level hint for other incorrect distractors
        default_by_concept = {
            "qubits_and_states": "basis_wire_ordering_confusion",
            "superposition": "superposition_as_classical_state",
            "quantum_measurement": "measurement_determinism_fallacy",
            "entanglement": "missing_entanglement_product_state",
            "quantum_interference": "phase_interference_misunderstanding",
            "circuit_optimization": "unoptimized_redundant_gates",
        }
        fallback_code = default_by_concept.get(task.summary.concept_id)
        if fallback_code:
            return [
                _build_diagnosis(
                    fallback_code,
                    confidence=0.70,
                    evidence={"selected_option": selected_option, "fallback": True},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            ]
        return []

    if circuit is None:
        return []

    findings: list[MisconceptionDiagnosis] = []
    check_map = {c["name"]: bool(c["passed"]) for c in evaluation.checks}

    # 2. Functionally equivalent state, but violates optimization gate/CNOT limits
    if (
        (evaluation.state_fidelity is not None and evaluation.state_fidelity >= 0.99)
        and (not check_map.get("max_gates", True) or not check_map.get("max_cnots", True))
    ):
        findings.append(
            _build_diagnosis(
                "unoptimized_redundant_gates",
                confidence=0.96,
                evidence={
                    "state_fidelity": evaluation.state_fidelity,
                    "gate_count": len(circuit.gates),
                },
                learner_id=learner_id,
                attempt_id=attempt_id,
                task_id=task_id,
                detected_at=detected_at,
            )
        )
        return findings

    # 3. Missing measurement check when qubits were not measured
    if spec.require_measurement and not check_map.get("measurements", True):
        findings.append(
            _build_diagnosis(
                "measurement_determinism_fallacy",
                confidence=0.90,
                evidence={"measured_qubits": len(circuit.measurements), "num_qubits": circuit.num_qubits},
                learner_id=learner_id,
                attempt_id=attempt_id,
                task_id=task_id,
                detected_at=detected_at,
            )
        )

    # 4. Counterfactual: CNOT control/target reversal test
    cx_indices = [idx for idx, g in enumerate(circuit.gates) if g.name.lower() == "cx"]
    if cx_indices and circuit.num_qubits >= 2:
        flipped_gates = [
            Gate(
                name=g.name,
                qubits=[g.qubits[1], g.qubits[0]] if g.name.lower() == "cx" else list(g.qubits),
                params=list(g.params),
                layer=g.layer,
            )
            for g in circuit.gates
        ]
        if _counterfactual_passes(task, _clone_with_gates(circuit, flipped_gates)):
            findings.append(
                _build_diagnosis(
                    "cnot_control_target_reversal",
                    confidence=0.95,
                    evidence={"counterfactual_fix": "swapped_cx_control_target"},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            )
            return findings

    # 5. Counterfactual: non-commutative gate order reversal test
    if len(circuit.gates) >= 2:
        reversed_gates = [
            Gate(
                name=g.name,
                qubits=list(g.qubits),
                params=list(g.params),
                layer=idx,
            )
            for idx, g in enumerate(reversed(circuit.gates))
        ]
        if _counterfactual_passes(task, _clone_with_gates(circuit, reversed_gates)):
            findings.append(
                _build_diagnosis(
                    "gate_order_noncommutativity",
                    confidence=0.92,
                    evidence={"counterfactual_fix": "reversed_gate_order"},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            )
            return findings

    # 6. Counterfactual: qubit wire index permutation (wire ordering confusion)
    if circuit.num_qubits >= 2 and circuit.gates:
        swapped_wire_gates = [
            Gate(
                name=g.name,
                qubits=[1 - q if q in (0, 1) else q for q in g.qubits],
                params=list(g.params),
                layer=g.layer,
            )
            for g in circuit.gates
        ]
        if _counterfactual_passes(task, _clone_with_gates(circuit, swapped_wire_gates)):
            findings.append(
                _build_diagnosis(
                    "basis_wire_ordering_confusion",
                    confidence=0.91,
                    evidence={"counterfactual_fix": "swapped_qubit_0_and_1"},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            )
            return findings

    # 7. Quantum state & entanglement physics checks
    try:
        qc = circuit_without_measurements(circuit)
        sv = Statevector.from_instruction(qc)
        probs = np.asarray(sv.probabilities(), dtype=np.float64)
        max_prob = float(np.max(probs))
    except Exception:
        return findings

    # 7a. Relative phase mismatch: probabilities match target while complex state fidelity fails
    if (
        (evaluation.measurement_tvd is not None and evaluation.measurement_tvd <= 0.03)
        and (evaluation.state_fidelity is not None and evaluation.state_fidelity < 0.85)
    ) or any(
        name.startswith("forbidden_gate:") and not passed for name, passed in check_map.items()
    ):
        findings.append(
            _build_diagnosis(
                "phase_interference_misunderstanding",
                confidence=0.93,
                evidence={
                    "measurement_tvd": evaluation.measurement_tvd,
                    "state_fidelity": evaluation.state_fidelity,
                },
                learner_id=learner_id,
                attempt_id=attempt_id,
                task_id=task_id,
                detected_at=detected_at,
            )
        )
        return findings

    # 7b. Entanglement task yielding separable product state (reduced purity ~ 1.0)
    if (
        task.summary.concept_id in {"entanglement", "quantum_algorithms"}
        and circuit.num_qubits >= 2
        and ("cx" in spec.required_gates or task.summary.concept_id == "entanglement")
    ):
        rho0 = partial_trace(sv, list(range(1, circuit.num_qubits)))
        purity = float(np.real(np.trace(np.asarray(rho0.data) @ np.asarray(rho0.data))))
        if purity >= 0.95:
            findings.append(
                _build_diagnosis(
                    "missing_entanglement_product_state",
                    confidence=0.90,
                    evidence={"reduced_qubit0_purity": round(purity, 4), "expected_entangled_purity": 0.5},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            )
            return findings

    # 7c. Superposition task yielding classical basis state (max probability ~ 1.0)
    if (
        task.summary.concept_id in {"superposition", "quantum_measurement"}
        and spec.target_probs_wire is not None
        and max(spec.target_probs_wire.values()) <= 0.60
        and max_prob >= 0.98
    ):
        findings.append(
            _build_diagnosis(
                "superposition_as_classical_state",
                confidence=0.89,
                evidence={"max_basis_probability": round(max_prob, 4)},
                learner_id=learner_id,
                attempt_id=attempt_id,
                task_id=task_id,
                detected_at=detected_at,
            )
        )

    return findings
