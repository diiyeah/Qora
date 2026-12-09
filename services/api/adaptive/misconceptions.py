"""Execution-grounded quantum misconception detection across 9 categories + insufficient-evidence handling (Feature Group D)."""

from dataclasses import dataclass
import math
from typing import Any
import uuid

import numpy as np
from qiskit.quantum_info import Statevector, partial_trace

from packages.schema.adaptive import (
    DiagnosisStatus,
    EvaluationFeedback,
    MisconceptionDiagnosis,
)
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
        title="1. Superposition Misunderstanding (Classical Basis State)",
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
        title="2. Measurement Misunderstanding (Deterministic Assumption / Missing Readout)",
        description="Omitting measurement operations or assuming superposition measurement guarantees a single fixed outcome.",
        corrective_explanation=(
            "Quantum measurement projects a superposition onto a classical bit probabilistically according to |alpha|^2 and |beta|^2, "
            "and circuits must explicitly measure qubits into classical bits."
        ),
        recommended_action="Complete the superposition measurement exercise and verify explicit qubit-to-clbit readout.",
        recommended_task_id="task_measure_superposition_code",
    ),
    "missing_entanglement_product_state": MisconceptionTemplate(
        code="missing_entanglement_product_state",
        concept_id="entanglement",
        title="3. Entanglement Misunderstanding (Product-State Independence)",
        description="Building separable single-qubit superpositions without active two-qubit entanglement, leaving qubit reduced states pure.",
        corrective_explanation=(
            "Applying H to individual qubits without an active controlled gate (such as CX with a superposed control) "
            "produces a separable product state (purity 1.0) rather than correlated entangled outcomes."
        ),
        recommended_action="Build the |Phi+> Bell state with H(0) followed by CX(0, 1) and inspect reduced Bloch purity r=0.",
        recommended_task_id="task_bell_phi_plus",
    ),
    "quantum_gate_misunderstanding": MisconceptionTemplate(
        code="quantum_gate_misunderstanding",
        concept_id="quantum_gates",
        title="4. Quantum Gate / Rotation Parameter Misunderstanding",
        description="Applying an incorrect single-qubit gate or miscalculating a continuous rotation angle (RX, RY, RZ).",
        corrective_explanation=(
            "Continuous rotation gates rotate by angle theta so probabilities follow cos^2(theta/2) and sin^2(theta/2) "
            "(note the half-angle factor theta/2!)."
        ),
        recommended_action="Review lesson 4 on Bloch sphere rotations and check the half-angle formula for RY(theta).",
        recommended_task_id="task_ry_biased_superposition",
    ),
    "cnot_control_target_reversal": MisconceptionTemplate(
        code="cnot_control_target_reversal",
        concept_id="quantum_gates",
        title="5. Control-Target Confusion in Multi-Qubit Gates",
        description="Swapping the control and target wire roles in a CX gate, preventing the intended conditional flip.",
        corrective_explanation=(
            "In CX(control, target), the first qubit controls whether Pauli-X acts on the second qubit. "
            "Reversing CX(a, b) to CX(b, a) leaves the intended target unchanged when the second wire is |0>."
        ),
        recommended_action="Practice explicit CX control/target wiring with the Controlled-NOT target flip task.",
        recommended_task_id="task_cnot_control_flip",
    ),
    "phase_interference_misunderstanding": MisconceptionTemplate(
        code="phase_interference_misunderstanding",
        concept_id="quantum_interference",
        title="6. Measurement Probability vs Relative Phase Misunderstanding",
        description="Confusing Born probabilities with complex amplitudes or missing relative phase flips that drive interference.",
        corrective_explanation=(
            "Relative phases (such as -1 in |-> or |Psi->) leave single-step Z-basis probabilities unchanged, "
            "yet reverse constructive/destructive interference under subsequent Hadamard gates."
        ),
        recommended_action="Construct the H-Z-H interference gate sequence and review relative vs global phase.",
        recommended_task_id="task_z_phase_interference",
    ),
    "gate_order_noncommutativity": MisconceptionTemplate(
        code="gate_order_noncommutativity",
        concept_id="quantum_circuits",
        title="7. Circuit-Order Misunderstanding (Non-Commutativity)",
        description="Using the right gates in the wrong execution sequence because quantum gates generally do not commute.",
        corrective_explanation=(
            "Circuit layers execute left-to-right; for example, CX(0, 1) followed by H(0) leaves q[1] unflipped, "
            "whereas H(0) followed by CX(0, 1) creates entanglement."
        ),
        recommended_action="Debug the Bell circuit gate sequence to practice left-to-right non-commutative execution.",
        recommended_task_id="task_debug_cnot_order",
    ),
    "basis_wire_ordering_confusion": MisconceptionTemplate(
        code="basis_wire_ordering_confusion",
        concept_id="qubits_and_states",
        title="8a. Wire Indexing & Bitstring Endianness Confusion",
        description="Addressing the wrong qubit wire index (e.g., q[1] instead of q[0]) or misreading left-to-right bitstrings.",
        corrective_explanation=(
            "Qubit 0 is wire q[0] (the leftmost bit in Qora's readout strings). Applying X to q[1] produces '01', "
            "whereas applying X to q[0] produces '10'."
        ),
        recommended_action="Review wire ordering and verify single-qubit basis preparation on q[0].",
        recommended_task_id="task_basis_measurement_quiz",
    ),
    "statevector_interpretation_error": MisconceptionTemplate(
        code="statevector_interpretation_error",
        concept_id="quantum_measurement",
        title="8b. Statevector Interpretation Error (Amplitudes vs Probabilities)",
        description="Confusing complex statevector amplitudes with squared probabilities or ignoring normalization constraints.",
        corrective_explanation=(
            "In |psi> = alpha|0> + beta|1>, amplitudes alpha and beta can be negative or complex and satisfy |alpha|^2 + |beta|^2 = 1; "
            "measurement probabilities are always non-negative squared magnitudes."
        ),
        recommended_action="Inspect complex statevector entries alongside measurement histograms in Lesson 3.",
        recommended_task_id="task_measurement_collapse_quiz",
    ),
    "quantum_algorithm_misunderstanding": MisconceptionTemplate(
        code="quantum_algorithm_misunderstanding",
        concept_id="quantum_algorithms",
        title="9. Quantum Algorithm Misunderstanding (Missing Kickback or Interference)",
        description="Omitting ancilla |-> phase-kickback preparation or the final interference Hadamard layer in an algorithm circuit.",
        corrective_explanation=(
            "Algorithms like Deutsch-Jozsa and Grover rely on initializing ancilla/query superpositions, applying the oracle, "
            "and applying a final interference/diffusion layer to convert phase shifts into measurable basis outcomes."
        ),
        recommended_action="Step through the Deutsch-Jozsa and Grover demonstrations in the Algorithm Playground.",
        recommended_task_id="task_deutsch_balanced_oracle",
    ),
    "unoptimized_redundant_gates": MisconceptionTemplate(
        code="unoptimized_redundant_gates",
        concept_id="circuit_optimization",
        title="Redundant Self-Inverse Gates Left Unsimplified",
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


def detect_misconceptions_with_status(
    *,
    task: InternalTaskSpec,
    evaluation: EvaluationFeedback,
    circuit: Circuit | None = None,
    selected_option: int | None = None,
    learner_id: str | None = None,
    attempt_id: str | None = None,
    detected_at: str | None = None,
) -> tuple[list[MisconceptionDiagnosis], DiagnosisStatus]:
    """Identify specific quantum misconceptions or explicitly return 'insufficient_evidence' when uncertain."""
    if evaluation.passed:
        return [], "passed"

    task_id = task.summary.task_id
    spec = task.verification

    # 1. Assessment distractor mapping (only mapped distractors yield high-confidence diagnosis;
    # unmapped distractors return insufficient_evidence rather than fabricating a misconception!)
    if selected_option is not None:
        for opt_idx, code in spec.distractor_misconceptions:
            if opt_idx == selected_option and code in MISCONCEPTION_CATALOG:
                diag = _build_diagnosis(
                    code,
                    confidence=0.92,
                    evidence={"selected_option": selected_option, "task_id": task_id},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
                return [diag], "confirmed_misconception"
        return [], "insufficient_evidence"

    if circuit is None:
        return [], "insufficient_evidence"

    # Empty circuit with zero gates on non-superposition tasks -> insufficient evidence (not yet attempted)
    if len(circuit.gates) == 0 and len(circuit.measurements) > 0 and task.summary.concept_id not in {"superposition"}:
        return [], "insufficient_evidence"

    check_map = {c["name"]: bool(c["passed"]) for c in evaluation.checks}

    # 2. Functionally equivalent state, but violates optimization gate/CNOT/depth limits
    if (
        (evaluation.state_fidelity is not None and evaluation.state_fidelity >= 0.99)
        and (
            not check_map.get("max_gates", True)
            or not check_map.get("max_cnots", True)
            or not check_map.get("max_depth", True)
        )
    ):
        return [
            _build_diagnosis(
                "unoptimized_redundant_gates",
                confidence=0.96,
                evidence={"state_fidelity": evaluation.state_fidelity, "gate_count": len(circuit.gates)},
                learner_id=learner_id,
                attempt_id=attempt_id,
                task_id=task_id,
                detected_at=detected_at,
            )
        ], "confirmed_misconception"

    # 3. Missing measurement check when qubits were not measured
    if spec.require_measurement and not check_map.get("measurements", True):
        return [
            _build_diagnosis(
                "measurement_determinism_fallacy",
                confidence=0.90,
                evidence={"measured_qubits": len(circuit.measurements), "num_qubits": circuit.num_qubits},
                learner_id=learner_id,
                attempt_id=attempt_id,
                task_id=task_id,
                detected_at=detected_at,
            )
        ], "confirmed_misconception"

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
            return [
                _build_diagnosis(
                    "cnot_control_target_reversal",
                    confidence=0.95,
                    evidence={"counterfactual_fix": "swapped_cx_control_target"},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            ], "confirmed_misconception"

    # 5. Counterfactual: non-commutative gate order reversal test
    if len(circuit.gates) >= 2:
        reversed_gates = [
            Gate(name=g.name, qubits=list(g.qubits), params=list(g.params), layer=idx)
            for idx, g in enumerate(reversed(circuit.gates))
        ]
        if _counterfactual_passes(task, _clone_with_gates(circuit, reversed_gates)):
            return [
                _build_diagnosis(
                    "gate_order_noncommutativity",
                    confidence=0.92,
                    evidence={"counterfactual_fix": "reversed_gate_order"},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            ], "confirmed_misconception"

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
            return [
                _build_diagnosis(
                    "basis_wire_ordering_confusion",
                    confidence=0.91,
                    evidence={"counterfactual_fix": "swapped_qubit_0_and_1"},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            ], "confirmed_misconception"

    # 7. Quantum gate / rotation angle confusion (category #4)
    param_gates = [g for g in circuit.gates if g.name.lower() in {"rx", "ry", "rz", "p"} and g.params]
    if param_gates and spec.target_probs_wire is not None and len(spec.target_probs_wire) == 2:
        # Check if half-angle vs full-angle confusion happened (e.g. passed theta/2 or 2*theta)
        for scale_label, factor in (("half_angle_confusion", 2.0), ("double_angle_confusion", 0.5)):
            scaled_gates = [
                Gate(
                    name=g.name,
                    qubits=list(g.qubits),
                    params=[g.params[0] * factor] if g.name.lower() in {"rx", "ry", "rz", "p"} and g.params else list(g.params),
                    layer=g.layer,
                )
                for g in circuit.gates
            ]
            if _counterfactual_passes(task, _clone_with_gates(circuit, scaled_gates)):
                return [
                    _build_diagnosis(
                        "quantum_gate_misunderstanding",
                        confidence=0.90,
                        evidence={"parameter_issue": scale_label, "submitted_angle": param_gates[0].params[0]},
                        learner_id=learner_id,
                        attempt_id=attempt_id,
                        task_id=task_id,
                        detected_at=detected_at,
                    )
                ], "confirmed_misconception"

        # Or swapped P(0) vs P(1) -> pi - theta
        flipped_angle_gates = [
            Gate(
                name=g.name,
                qubits=list(g.qubits),
                params=[math.pi - g.params[0]] if g.name.lower() in {"rx", "ry"} and g.params else list(g.params),
                layer=g.layer,
            )
            for g in circuit.gates
        ]
        if _counterfactual_passes(task, _clone_with_gates(circuit, flipped_angle_gates)):
            return [
                _build_diagnosis(
                    "quantum_gate_misunderstanding",
                    confidence=0.88,
                    evidence={"parameter_issue": "inverted_cos_sin_probability_mapping"},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            ], "confirmed_misconception"

    # 8. Quantum physics / statevector checks
    try:
        qc = circuit_without_measurements(circuit)
        sv = Statevector.from_instruction(qc)
        probs = np.asarray(sv.probabilities(), dtype=np.float64)
        max_prob = float(np.max(probs))
    except Exception:
        return [], "insufficient_evidence"

    # 8a. Relative phase vs statevector amplitude confusion (#6 / #8b)
    if (
        (evaluation.measurement_tvd is not None and evaluation.measurement_tvd <= 0.03)
        and (evaluation.state_fidelity is not None and evaluation.state_fidelity < 0.85)
    ) or any(
        name.startswith("forbidden_gate:") and not passed for name, passed in check_map.items()
    ):
        return [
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
        ], "confirmed_misconception"

    # 8b. Quantum algorithm missing final interference / oracle kickback (#9)
    if task.summary.concept_id == "quantum_algorithms" and task.summary.category == "algorithm":
        # e.g. Deutsch oracle missing final H(0) or GHZ missing second CX
        h_count = sum(1 for g in circuit.gates if g.name.lower() == "h")
        cx_count = sum(1 for g in circuit.gates if g.name.lower() == "cx")
        if ("deutsch" in task_id and h_count < 3) or ("ghz" in task_id and cx_count < 2):
            return [
                _build_diagnosis(
                    "quantum_algorithm_misunderstanding",
                    confidence=0.88,
                    evidence={"h_count": h_count, "cx_count": cx_count, "task_id": task_id},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            ], "confirmed_misconception"

    # 8c. Entanglement task yielding separable product state (reduced purity ~ 1.0)
    if (
        task.summary.concept_id in {"entanglement", "quantum_algorithms"}
        and circuit.num_qubits >= 2
        and ("cx" in spec.required_gates or task.summary.concept_id == "entanglement")
    ):
        rho0 = partial_trace(sv, list(range(1, circuit.num_qubits)))
        purity = float(np.real(np.trace(np.asarray(rho0.data) @ np.asarray(rho0.data))))
        if purity >= 0.95:
            return [
                _build_diagnosis(
                    "missing_entanglement_product_state",
                    confidence=0.90,
                    evidence={"reduced_qubit0_purity": round(purity, 4), "expected_entangled_purity": 0.5},
                    learner_id=learner_id,
                    attempt_id=attempt_id,
                    task_id=task_id,
                    detected_at=detected_at,
                )
            ], "confirmed_misconception"

    # 8d. Superposition task yielding classical basis state (max probability ~ 1.0)
    if (
        task.summary.concept_id in {"superposition", "quantum_measurement"}
        and spec.target_probs_wire is not None
        and max(spec.target_probs_wire.values()) <= 0.60
        and max_prob >= 0.98
    ):
        return [
            _build_diagnosis(
                "superposition_as_classical_state",
                confidence=0.89,
                evidence={"max_basis_probability": round(max_prob, 4)},
                learner_id=learner_id,
                attempt_id=attempt_id,
                task_id=task_id,
                detected_at=detected_at,
            )
        ], "confirmed_misconception"

    return [], "insufficient_evidence"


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
    """Backward-compatible wrapper returning confirmed misconception diagnoses."""
    diagnoses, _ = detect_misconceptions_with_status(
        task=task,
        evaluation=evaluation,
        circuit=circuit,
        selected_option=selected_option,
        learner_id=learner_id,
        attempt_id=attempt_id,
        detected_at=detected_at,
    )
    return diagnoses
