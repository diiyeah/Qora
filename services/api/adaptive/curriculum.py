"""Structured 9-concept Quantum Computing curriculum, visible/hidden test cases, and 3-level progressive hints."""

from dataclasses import dataclass
import math
from typing import Literal, Mapping

from packages.schema.adaptive import (
    ConceptSpec,
    CurriculumResponse,
    ExperienceLevel,
    TaskSpecSummary,
    TestCaseSummary,
)
from packages.schema.models import Circuit, Gate


@dataclass(frozen=True)
class TestCaseSpec:
    """Single deterministic test case (visible or server-only hidden)."""

    case_id: str
    name: str
    visibility: Literal["visible", "hidden"]
    description: str
    initial_gates: tuple[Gate, ...] = ()
    target_state_wire: Mapping[str, complex] | None = None
    target_probs_wire: Mapping[str, float] | None = None
    min_fidelity: float = 0.99
    max_tvd: float = 0.02
    require_entangled: bool = False
    weight: float = 1.0


@dataclass(frozen=True)
class TaskVerificationSpec:
    """Internal server-side verification rules and reference solution (never exposed to clients)."""

    target_state_wire: Mapping[str, complex] | None = None
    target_probs_wire: Mapping[str, float] | None = None
    num_qubits: int | None = None
    require_measurement: bool = False
    required_gates: tuple[str, ...] = ()
    forbidden_gates: tuple[str, ...] = ()
    min_gates: int | None = None
    max_gates: int | None = None
    max_cnots: int | None = None
    max_depth: int | None = None
    correct_option_index: int | None = None
    distractor_misconceptions: tuple[tuple[int, str], ...] = ()
    solution_explanation: str = ""
    reference_circuit: Circuit | None = None
    test_cases: tuple[TestCaseSpec, ...] = ()


@dataclass(frozen=True)
class InternalTaskSpec:
    summary: TaskSpecSummary
    verification: TaskVerificationSpec

    def to_public_summary(self, *, expose_hints: bool = False) -> TaskSpecSummary:
        """Return client-safe TaskSpecSummary (no hidden tests, no solution leaks)."""
        return self.summary.model_copy(
            update={
                "hints": list(self.summary.hints) if expose_hints else [],
                "hint_count": len(self.summary.hints),
            }
        )


_INV_SQRT2 = 1.0 / math.sqrt(2.0)

CONCEPTS: tuple[ConceptSpec, ...] = (
    ConceptSpec(
        concept_id="qubits_and_states",
        name="Qubits & Quantum States",
        description="Computational basis states |0> and |1>, Pauli-X bit flips, and qubit wire ordering.",
        level=1,
        prerequisites=[],
        mastery_threshold=0.60,
    ),
    ConceptSpec(
        concept_id="superposition",
        name="Superposition",
        description="Creating equal superpositions |+> and |-> with the Hadamard gate beyond classical randomness.",
        level=1,
        prerequisites=["qubits_and_states"],
        mastery_threshold=0.60,
    ),
    ConceptSpec(
        concept_id="quantum_measurement",
        name="Quantum Measurement",
        description="Measurement collapse, Born rule probabilities, and classical bit readout mappings.",
        level=1,
        prerequisites=["qubits_and_states"],
        mastery_threshold=0.60,
    ),
    ConceptSpec(
        concept_id="quantum_gates",
        name="Quantum Gates",
        description="Single-qubit rotations (RX, RY, RZ) and multi-qubit controlled operations (CX, SWAP).",
        level=2,
        prerequisites=["qubits_and_states", "superposition"],
        mastery_threshold=0.65,
    ),
    ConceptSpec(
        concept_id="quantum_circuits",
        name="Quantum Circuits",
        description="Gate sequencing, non-commutativity, circuit layers, and debugging gate order.",
        level=2,
        prerequisites=["quantum_gates", "quantum_measurement"],
        mastery_threshold=0.65,
    ),
    ConceptSpec(
        concept_id="entanglement",
        name="Entanglement",
        description="Maximally entangled Bell states (Phi+, Phi-, Psi+, Psi-) and correlated outcomes.",
        level=3,
        prerequisites=["superposition", "quantum_circuits"],
        mastery_threshold=0.65,
    ),
    ConceptSpec(
        concept_id="quantum_interference",
        name="Quantum Interference",
        description="Relative phase manipulation (Z, S, T) and constructive/destructive amplitude interference.",
        level=3,
        prerequisites=["superposition", "quantum_gates"],
        mastery_threshold=0.65,
    ),
    ConceptSpec(
        concept_id="quantum_algorithms",
        name="Quantum Algorithms",
        description="Phase kickback in Deutsch's algorithm and scaling entanglement to multi-qubit GHZ states.",
        level=4,
        prerequisites=["entanglement", "quantum_interference"],
        mastery_threshold=0.65,
    ),
    ConceptSpec(
        concept_id="circuit_optimization",
        name="Quantum Circuit Optimization",
        description="Eliminating redundant gates and reducing CNOT count and depth for noisy execution.",
        level=4,
        prerequisites=["quantum_circuits", "quantum_gates"],
        mastery_threshold=0.65,
    ),
)

CONCEPTS_BY_ID: dict[str, ConceptSpec] = {c.concept_id: c for c in CONCEPTS}


def difficulty_to_tier(difficulty: int) -> ExperienceLevel:
    if difficulty <= 1:
        return "beginner"
    if difficulty <= 3:
        return "intermediate"
    return "advanced"


def _circuit(
    num_qubits: int,
    num_clbits: int,
    gates: list[tuple[str, list[int], list[float], int]],
    measurements: list[tuple[int, int]],
    task_id: str,
) -> Circuit:
    return Circuit.model_validate(
        {
            "num_qubits": num_qubits,
            "num_clbits": num_clbits,
            "gates": [
                {"name": name, "qubits": qubits, "params": params, "layer": layer}
                for name, qubits, params, layer in gates
            ],
            "measurements": [{"qubit": q, "clbit": c} for q, c in measurements],
            "metadata": {"framework": "qiskit", "task_id": task_id},
        }
    )


def _visible_summaries(cases: tuple[TestCaseSpec, ...]) -> list[TestCaseSummary]:
    return [
        TestCaseSummary(
            case_id=tc.case_id,
            name=tc.name,
            visibility="visible",
            description=tc.description,
        )
        for tc in cases
        if tc.visibility == "visible"
    ]


def _hidden_count(cases: tuple[TestCaseSpec, ...]) -> int:
    return sum(1 for tc in cases if tc.visibility == "hidden")


def _task(
    *,
    task_id: str,
    title: str,
    concept_id: str,
    secondary_concepts: list[str],
    difficulty: int,
    task_type: Literal["circuit", "code", "assessment"],
    category: Literal[
        "conceptual",
        "mcq",
        "gate_exercise",
        "circuit_construction",
        "probability",
        "debugging",
        "algorithm",
        "optimization",
    ],
    prompt: str,
    expected_behavior: str,
    evaluation_criteria: list[str],
    hints: list[str],
    estimated_minutes: int,
    starter_circuit: Circuit | None = None,
    starter_code: str | None = None,
    assessment_options: list[str] | None = None,
    verification: TaskVerificationSpec,
) -> InternalTaskSpec:
    summary = TaskSpecSummary(
        task_id=task_id,
        title=title,
        concept_id=concept_id,
        secondary_concepts=secondary_concepts,
        difficulty=difficulty,
        difficulty_tier=difficulty_to_tier(difficulty),
        task_type=task_type,
        category=category,
        prompt=prompt,
        expected_behavior=expected_behavior,
        evaluation_criteria=evaluation_criteria,
        visible_test_cases=_visible_summaries(verification.test_cases),
        hidden_test_count=_hidden_count(verification.test_cases),
        max_score=100.0,
        hint_count=len(hints),
        hints=hints,
        estimated_minutes=estimated_minutes,
        starter_circuit=starter_circuit,
        starter_code=starter_code,
        assessment_options=assessment_options or [],
        source="curated",
        validated=True,
    )
    return InternalTaskSpec(summary=summary, verification=verification)


TASKS: tuple[InternalTaskSpec, ...] = (
    _task(
        task_id="task_bit_flip_x",
        title="Prepare Computational Basis |1>",
        concept_id="qubits_and_states",
        secondary_concepts=[],
        difficulty=1,
        task_type="circuit",
        category="circuit_construction",
        prompt="Apply an X gate to qubit 0 to transform |0> into |1>, and measure qubit 0 into classical bit 0.",
        expected_behavior="Output state |1> with 100% probability of measuring '1'.",
        evaluation_criteria=["1 qubit", "State fidelity >= 0.99", "Explicit measurement q[0]->c[0]"],
        hints=[
            "Think about which Pauli gate acts as a quantum NOT bit flip.",
            "Apply the X gate onto qubit wire q[0] at layer 0.",
            "Place X on q[0] and ensure MEASURE connects q[0] to c[0].",
        ],
        estimated_minutes=3,
        starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_bit_flip_x"),
        starter_code="circuit = QuantumCircuit(1, 1)\n# Add X gate on qubit 0\ncircuit.measure(0, 0)\n",
        verification=TaskVerificationSpec(
            target_state_wire={"1": 1.0},
            target_probs_wire={"1": 1.0},
            num_qubits=1,
            require_measurement=True,
            required_gates=("x",),
            reference_circuit=_circuit(1, 1, [("x", [0], [], 0)], [(0, 0)], "task_bit_flip_x"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_basis_1",
                    name="Prepare |1> from |0>",
                    visibility="visible",
                    description="Verify final probability P(1) = 1.0.",
                    target_probs_wire={"1": 1.0},
                ),
                TestCaseSpec(
                    case_id="hid_sv_1",
                    name="Hidden Basis State Fidelity",
                    visibility="hidden",
                    description="Check exact complex statevector |1>.",
                    target_state_wire={"1": 1.0},
                ),
            ),
            solution_explanation="X maps |0> to |1>, yielding 100% probability of measuring '1'.",
        ),
    ),
    _task(
        task_id="task_basis_measurement_quiz",
        title="Wire Ordering & Basis Measurement Check",
        concept_id="qubits_and_states",
        secondary_concepts=["quantum_measurement"],
        difficulty=1,
        task_type="assessment",
        category="mcq",
        prompt=(
            "In Qora's convention (qubit 0 on the left), if a 2-qubit register starts in |00> "
            "and you apply X only to qubit 0 before measuring both wires into c[0] and c[1], "
            "what bitstring do you observe?"
        ),
        expected_behavior="Identify '10' as the observed bitstring.",
        evaluation_criteria=["Correct option selected"],
        hints=[
            "Remember Qora places qubit 0 on the leftmost side of readout strings.",
            "Only qubit 0 was flipped from 0 to 1; qubit 1 stays in |0>.",
            "Combine q[0]=1 on the left and q[1]=0 on the right.",
        ],
        estimated_minutes=2,
        assessment_options=["00", "01", "10", "11"],
        verification=TaskVerificationSpec(
            correct_option_index=2,
            distractor_misconceptions=((1, "basis_wire_ordering_confusion"),),
            solution_explanation="With qubit 0 on the left, X(q0) flips q0 to 1 while q1 stays 0, producing '10'.",
        ),
    ),
    _task(
        task_id="task_hadamard_plus",
        title="Create Equal Superposition |+>",
        concept_id="superposition",
        secondary_concepts=[],
        difficulty=1,
        task_type="circuit",
        category="circuit_construction",
        prompt="Apply a Hadamard (H) gate to qubit 0 to prepare |+> = (|0> + |1>)/sqrt(2), and measure q[0] -> c[0].",
        expected_behavior="Equal 50%/50% probability split in state |+>.",
        evaluation_criteria=["1 qubit", "Positive X-basis phase |+>", "Measurement mapped"],
        hints=[
            "Think about which single-qubit gate maps |0> to an equal superposition.",
            "The Hadamard gate H transforms |0> into (|0> + |1>)/sqrt(2).",
            "Place H on q[0] at layer 0 and ensure q[0] -> c[0] measurement is present.",
        ],
        estimated_minutes=3,
        starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_hadamard_plus"),
        starter_code="circuit = QuantumCircuit(1, 1)\n# Prepare |+> superposition\ncircuit.measure(0, 0)\n",
        verification=TaskVerificationSpec(
            target_state_wire={"0": _INV_SQRT2, "1": _INV_SQRT2},
            target_probs_wire={"0": 0.5, "1": 0.5},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h",),
            reference_circuit=_circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], "task_hadamard_plus"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_prob_5050",
                    name="50/50 Superposition Probabilities",
                    visibility="visible",
                    description="Check P(0)=0.50 and P(1)=0.50.",
                    target_probs_wire={"0": 0.5, "1": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_plus_phase",
                    name="Hidden Relative Phase |+>",
                    visibility="hidden",
                    description="Verify positive relative phase distinguishing |+> from |->.",
                    target_state_wire={"0": _INV_SQRT2, "1": _INV_SQRT2},
                ),
            ),
            solution_explanation="H|0> = (|0> + |1>)/sqrt(2) gives a 50/50 probability split with positive relative phase.",
        ),
    ),
    _task(
        task_id="task_minus_state_superposition",
        title="Prepare the |-> Superposition State",
        concept_id="superposition",
        secondary_concepts=["quantum_interference"],
        difficulty=2,
        task_type="circuit",
        category="circuit_construction",
        prompt="Prepare the state |-> = (|0> - |1>)/sqrt(2) on 1 qubit and measure q[0] -> c[0].",
        expected_behavior="Equal 50%/50% probabilities with negative relative phase (|0> - |1>)/sqrt(2).",
        evaluation_criteria=["1 qubit", "State fidelity with |-> >= 0.99", "Measurement mapped"],
        hints=[
            "Applying H to |1> (instead of |0>) flips the phase of the |1> component.",
            "Alternatively, apply Z after H to invert the relative phase of |+>.",
            "Place X on q[0] at layer 0, then H on q[0] at layer 1 (or H then Z).",
        ],
        estimated_minutes=4,
        starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_minus_state_superposition"),
        starter_code="circuit = QuantumCircuit(1, 1)\n# Prepare |-> state\ncircuit.measure(0, 0)\n",
        verification=TaskVerificationSpec(
            target_state_wire={"0": _INV_SQRT2, "1": -_INV_SQRT2},
            target_probs_wire={"0": 0.5, "1": 0.5},
            num_qubits=1,
            require_measurement=True,
            reference_circuit=_circuit(1, 1, [("x", [0], [], 0), ("h", [0], [], 1)], [(0, 0)], "task_minus_state_superposition"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_minus_prob",
                    name="50/50 Probability Check",
                    visibility="visible",
                    description="Check P(0)=0.50 and P(1)=0.50.",
                    target_probs_wire={"0": 0.5, "1": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_minus_phase",
                    name="Hidden Minus Relative Phase",
                    visibility="hidden",
                    description="Verify statevector matches (|0> - |1>)/sqrt(2).",
                    target_state_wire={"0": _INV_SQRT2, "1": -_INV_SQRT2},
                ),
            ),
            solution_explanation="H(X|0>) = H|1> = (|0> - |1>)/sqrt(2), matching |-> with negative relative phase.",
        ),
    ),
    _task(
        task_id="task_superposition_nature_quiz",
        title="Superposition vs Classical Unknown State",
        concept_id="superposition",
        secondary_concepts=[],
        difficulty=1,
        task_type="assessment",
        category="conceptual",
        prompt=(
            "If a qubit is prepared in |+> = (|0> + |1>)/sqrt(2), how does it differ from a classical coin "
            "that is secretly either heads (0) or tails (1) with 50% probability?"
        ),
        expected_behavior="Identify coherent phase interference under subsequent gates.",
        evaluation_criteria=["Correct option selected"],
        hints=[
            "Think about what happens if you apply another Hadamard gate H to |+> versus a classical coin flip.",
            "Classical mixtures cannot cancel amplitudes destructively.",
            "Coherent relative phases let H(|+>) interfere back to |0> deterministically.",
        ],
        estimated_minutes=2,
        assessment_options=[
            "There is no difference; superposition just means we do not know which bit value it already holds",
            "Amplitudes carry relative phase that interferes under subsequent gates like H(|+>) = |0>",
            "Measurement of |+> always returns 0 without randomness",
            "Superposition duplicates the qubit into two classical registers",
        ],
        verification=TaskVerificationSpec(
            correct_option_index=1,
            distractor_misconceptions=(
                (0, "superposition_as_classical_state"),
                (2, "measurement_determinism_fallacy"),
            ),
            solution_explanation="Superposition is a coherent linear combination of amplitudes capable of interference, unlike classical ignorance.",
        ),
    ),
    _task(
        task_id="task_measure_superposition_code",
        title="Measure Superposition via Qiskit Code",
        concept_id="quantum_measurement",
        secondary_concepts=["superposition"],
        difficulty=1,
        task_type="code",
        category="gate_exercise",
        prompt=(
            "Write Qiskit Python code defining `circuit = QuantumCircuit(1, 1)` that places qubit 0 "
            "into |+> and measures it into classical bit 0."
        ),
        expected_behavior="Code compiles to a 1-qubit circuit in |+> with measurement q[0]->c[0].",
        evaluation_criteria=["Sandbox execution succeeds", "Hadamard superposition", "Measurement mapped"],
        hints=[
            "Initialize `circuit = QuantumCircuit(1, 1)` so 1 classical bit receives the readout.",
            "Apply `circuit.h(0)` to prepare the superposition state.",
            "Call `circuit.measure(0, 0)` after `circuit.h(0)`.",
        ],
        estimated_minutes=4,
        starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_measure_superposition_code"),
        starter_code="circuit = QuantumCircuit(1, 1)\n# Add Hadamard and measurement\n",
        verification=TaskVerificationSpec(
            target_state_wire={"0": _INV_SQRT2, "1": _INV_SQRT2},
            target_probs_wire={"0": 0.5, "1": 0.5},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h",),
            reference_circuit=_circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], "task_measure_superposition_code"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_meas_probs",
                    name="Born Rule 50/50 Check",
                    visibility="visible",
                    description="Check P(0)=0.50, P(1)=0.50.",
                    target_probs_wire={"0": 0.5, "1": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_meas_sv",
                    name="Hidden Statevector Equivalence",
                    visibility="hidden",
                    description="Verify state before measurement matches |+>.",
                    target_state_wire={"0": _INV_SQRT2, "1": _INV_SQRT2},
                ),
            ),
            solution_explanation="Measuring H|0> collapses |+> to 0 or 1 with 50% Born-rule probability each.",
        ),
    ),
    _task(
        task_id="task_measurement_collapse_quiz",
        title="Measurement Probabilities & Repeated Shots",
        concept_id="quantum_measurement",
        secondary_concepts=["superposition"],
        difficulty=2,
        task_type="assessment",
        category="probability",
        prompt=(
            "You run `H(0)` followed by `measure(0, 0)` for 100 independent shots. "
            "What should you expect in the measurement counts?"
        ),
        expected_behavior="Recognize binomial sampling around 50/50 rather than deterministic or exact 50/50 outcomes.",
        evaluation_criteria=["Correct option selected"],
        hints=[
            "Each shot resets and prepares |+>, then collapses independently.",
            "Born probabilities give 50% chance per shot, like flipping a fair coin 100 times.",
            "Expect approximately 50 '0's and 50 '1's with statistical variance.",
        ],
        estimated_minutes=2,
        assessment_options=[
            "Always '0' on every shot because the qubit started in |0>",
            "Approximately 50 counts of '0' and 50 counts of '1', with sampling variance",
            "Guaranteed exact 50 '0's and 50 '1's on every 100-shot run",
            "No classical outcome until a CNOT gate is added",
        ],
        verification=TaskVerificationSpec(
            correct_option_index=1,
            distractor_misconceptions=((0, "measurement_determinism_fallacy"),),
            solution_explanation="Each shot samples 0 or 1 with probability 0.5, yielding ~50/50 counts with binomial variance.",
        ),
    ),
    _task(
        task_id="task_statevector_amplitudes_quiz",
        title="Statevector Amplitudes vs Probabilities",
        concept_id="quantum_measurement",
        secondary_concepts=["qubits_and_states"],
        difficulty=2,
        task_type="assessment",
        category="conceptual",
        prompt=(
            "Given the normalized statevector |psi> = (1/sqrt(2))|0> - (i/sqrt(2))|1>, "
            "what are the Z-basis measurement probabilities P(0) and P(1)?"
        ),
        expected_behavior="Identify P(0) = 0.5 and P(1) = 0.5 using squared magnitudes.",
        evaluation_criteria=["Correct option selected"],
        hints=[
            "Measurement probabilities equal |alpha|^2 and |beta|^2, not raw amplitude signs.",
            "Compute the complex modulus squared of -i/sqrt(2): |-i/sqrt(2)|^2 = (+1)/2.",
            "Both |0> and |1> have probability 0.50 because complex phases drop out of Z-basis magnitudes.",
        ],
        estimated_minutes=3,
        assessment_options=[
            "P(0) = 0.50, P(1) = -0.50",
            "P(0) = 0.50, P(1) = 0.50",
            "P(0) = 0.707, P(1) = 0.707",
            "P(0) = 1.00, P(1) = 0.00",
        ],
        verification=TaskVerificationSpec(
            correct_option_index=1,
            distractor_misconceptions=(
                (0, "statevector_interpretation_error"),
                (2, "statevector_interpretation_error"),
            ),
            solution_explanation="Squared magnitudes |1/sqrt(2)|^2 = 0.5 and |-i/sqrt(2)|^2 = 0.5 yield non-negative probabilities summing to 1.",
        ),
    ),
    _task(
        task_id="task_ry_biased_superposition",
        title="Biased Superposition with RY Rotation",
        concept_id="quantum_gates",
        secondary_concepts=["superposition", "quantum_measurement"],
        difficulty=3,
        task_type="circuit",
        category="probability",
        prompt=(
            "Use an RY rotation gate on qubit 0 to prepare a state where measuring |0> has probability 0.25 "
            "and measuring |1> has probability 0.75. Measure q[0] -> c[0]."
        ),
        expected_behavior="Biased Born distribution P(0)=0.25, P(1)=0.75.",
        evaluation_criteria=["Uses RY gate", "Distribution TVD <= 0.02", "Measurement mapped"],
        hints=[
            "Recall RY(theta)|0> = cos(theta/2)|0> + sin(theta/2)|1>.",
            "Solve cos^2(theta/2) = 0.25, which means cos(theta/2) = 0.5.",
            "Set theta = 2*pi/3 (~2.0944 radians) on an RY gate on q[0].",
        ],
        estimated_minutes=6,
        starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_ry_biased_superposition"),
        starter_code="import math\ncircuit = QuantumCircuit(1, 1)\n# Add RY rotation\ncircuit.measure(0, 0)\n",
        verification=TaskVerificationSpec(
            target_probs_wire={"0": 0.25, "1": 0.75},
            num_qubits=1,
            require_measurement=True,
            required_gates=("ry",),
            reference_circuit=_circuit(1, 1, [("ry", [0], [2.0 * math.pi / 3.0], 0)], [(0, 0)], "task_ry_biased_superposition"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_ry_probs",
                    name="Biased Probability 25% / 75%",
                    visibility="visible",
                    description="Check P(0)=0.25, P(1)=0.75.",
                    target_probs_wire={"0": 0.25, "1": 0.75},
                ),
                TestCaseSpec(
                    case_id="hid_ry_tight",
                    name="Hidden Tight TVD Precision",
                    visibility="hidden",
                    description="Verify rotation angle precision within tight TVD tolerance.",
                    target_probs_wire={"0": 0.25, "1": 0.75},
                    max_tvd=0.01,
                ),
            ),
            solution_explanation="RY(2*pi/3)|0> yields cos^2(pi/3) = 0.25 for |0> and sin^2(pi/3) = 0.75 for |1>.",
        ),
    ),
    _task(
        task_id="task_cnot_control_flip",
        title="Controlled-NOT (CX) Target Flip",
        concept_id="quantum_gates",
        secondary_concepts=["qubits_and_states"],
        difficulty=2,
        task_type="circuit",
        category="gate_exercise",
        prompt="Use X and CX (control=0, target=1) to prepare |11> from |00>, and measure both qubits.",
        expected_behavior="State |11> with control q[0]=1 triggering target q[1] flip via CX(0, 1).",
        evaluation_criteria=["Uses CX gate", "State fidelity with |11> >= 0.99", "Both qubits measured"],
        hints=[
            "A CX gate only flips the target qubit if the control qubit is in |1>.",
            "First flip control qubit q[0] to |1> using an X gate.",
            "Place X(0) at layer 0 and CX(0, 1) (control=0, target=1) at layer 1.",
        ],
        estimated_minutes=4,
        starter_circuit=_circuit(2, 2, [], [(0, 0), (1, 1)], "task_cnot_control_flip"),
        starter_code="circuit = QuantumCircuit(2, 2)\n# Flip control q0 and apply CX(0, 1)\ncircuit.measure([0, 1], [0, 1])\n",
        verification=TaskVerificationSpec(
            target_state_wire={"11": 1.0},
            target_probs_wire={"11": 1.0},
            num_qubits=2,
            require_measurement=True,
            required_gates=("cx",),
            reference_circuit=_circuit(2, 2, [("x", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_cnot_control_flip"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_cnot_11",
                    name="Prepare |11>",
                    visibility="visible",
                    description="Check P(11) = 1.0.",
                    target_probs_wire={"11": 1.0},
                ),
                TestCaseSpec(
                    case_id="hid_cnot_sv",
                    name="Hidden Statevector |11>",
                    visibility="hidden",
                    description="Verify exact statevector |11> with CX used.",
                    target_state_wire={"11": 1.0},
                ),
            ),
            solution_explanation="X(0) prepares |10>, and CX(0, 1) flips target q[1] because control q[0]=1, yielding |11>.",
        ),
    ),
    _task(
        task_id="task_swap_qubits",
        title="Swap States Between Two Wires",
        concept_id="quantum_circuits",
        secondary_concepts=["quantum_gates"],
        difficulty=2,
        task_type="circuit",
        category="circuit_construction",
        prompt=(
            "The starter circuit prepares |10> (q[0]=1, q[1]=0). Add gate(s) to move the excitation to q[1] "
            "so the measured state is |01> (q[0]=0, q[1]=1)."
        ),
        expected_behavior="State |01> with at least 2 gates (e.g. X(0) followed by SWAP(0, 1)).",
        evaluation_criteria=["2 qubits", "State fidelity with |01> >= 0.99", "At least 2 gates"],
        hints=[
            "Think about a 2-qubit gate that exchanges the quantum states of two wires.",
            "Keep X(0) at layer 0, then swap q[0] and q[1].",
            "Place SWAP(0, 1) at layer 1 after X(0) (or implement SWAP via 3 CNOTs).",
        ],
        estimated_minutes=4,
        starter_circuit=_circuit(2, 2, [("x", [0], [], 0)], [(0, 0), (1, 1)], "task_swap_qubits"),
        starter_code="circuit = QuantumCircuit(2, 2)\ncircuit.x(0)\n# Swap q0 and q1\ncircuit.measure([0, 1], [0, 1])\n",
        verification=TaskVerificationSpec(
            target_state_wire={"01": 1.0},
            target_probs_wire={"01": 1.0},
            num_qubits=2,
            require_measurement=True,
            min_gates=2,
            reference_circuit=_circuit(2, 2, [("x", [0], [], 0), ("swap", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_swap_qubits"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_swap_01",
                    name="Excitation Swapped to q[1]",
                    visibility="visible",
                    description="Check P(01) = 1.0.",
                    target_probs_wire={"01": 1.0},
                ),
                TestCaseSpec(
                    case_id="hid_swap_sv",
                    name="Hidden Statevector |01>",
                    visibility="hidden",
                    description="Check exact statevector |01>.",
                    target_state_wire={"01": 1.0},
                ),
            ),
            solution_explanation="Applying SWAP(0, 1) to X(0)|00> = |10> moves the |1> excitation to q[1], yielding |01>.",
        ),
    ),
    _task(
        task_id="task_debug_cnot_order",
        title="Debug Gate Order in Bell Circuit",
        concept_id="quantum_circuits",
        secondary_concepts=["entanglement"],
        difficulty=2,
        task_type="circuit",
        category="debugging",
        prompt=(
            "The starter circuit applies CX(0, 1) BEFORE H(0), which leaves the qubits unentangled in |+0>. "
            "Reorder the gates so H(0) executes before CX(0, 1) to produce |Phi+> = (|00> + |11>)/sqrt(2)."
        ),
        expected_behavior="Entangled Bell state |Phi+> rather than separable |+0>.",
        evaluation_criteria=["State fidelity with |Phi+> >= 0.99", "Non-separable entanglement"],
        hints=[
            "Quantum gates execute from layer 0 upward and generally do not commute.",
            "When CX(0, 1) runs on |00> before H(0), control q[0]=0 so CX does nothing.",
            "Remove the starter gates and place H(0) at layer 0 followed by CX(0, 1) at layer 1.",
        ],
        estimated_minutes=4,
        starter_circuit=_circuit(
            2, 2, [("cx", [0, 1], [], 0), ("h", [0], [], 1)], [(0, 0), (1, 1)], "task_debug_cnot_order"
        ),
        starter_code="circuit = QuantumCircuit(2, 2)\n# Bug: CX runs before H\ncircuit.cx(0, 1)\ncircuit.h(0)\ncircuit.measure([0, 1], [0, 1])\n",
        verification=TaskVerificationSpec(
            target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
            target_probs_wire={"00": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            reference_circuit=_circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_debug_cnot_order"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_debug_bell",
                    name="Bell Correlation Distribution",
                    visibility="visible",
                    description="Check P(00)=0.50 and P(11)=0.50.",
                    target_probs_wire={"00": 0.5, "11": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_debug_entangled",
                    name="Hidden Entanglement & Phase Check",
                    visibility="hidden",
                    description="Verify exact |Phi+> phase and non-separable reduced purity.",
                    target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
                    require_entangled=True,
                ),
            ),
            solution_explanation="Quantum gates do not generally commute; H(0) must precede CX(0, 1) to entangle the control superposition.",
        ),
    ),
    _task(
        task_id="task_bell_phi_plus",
        title="Build the |Phi+> Bell State",
        concept_id="entanglement",
        secondary_concepts=["superposition", "quantum_circuits"],
        difficulty=2,
        task_type="circuit",
        category="circuit_construction",
        prompt="Create the maximally entangled Bell state |Phi+> = (|00> + |11>)/sqrt(2) and measure both qubits.",
        expected_behavior="P(00)=50%, P(11)=50%, zero probability on 01/10, positive Bell phase.",
        evaluation_criteria=["2 qubits", "Bell |Phi+> fidelity >= 0.99", "Entangled reduced state"],
        hints=[
            "Think about which gate creates superposition on the first qubit.",
            "Apply a Hadamard gate H to q[0] at layer 0.",
            "Connect q[0] and q[1] with CX(0, 1) (control=0, target=1) at layer 1.",
        ],
        estimated_minutes=4,
        starter_circuit=_circuit(2, 2, [], [(0, 0), (1, 1)], "task_bell_phi_plus"),
        starter_code="circuit = QuantumCircuit(2, 2)\n# Prepare Bell state |Phi+>\ncircuit.measure([0, 1], [0, 1])\n",
        verification=TaskVerificationSpec(
            target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
            target_probs_wire={"00": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            reference_circuit=_circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_bell_phi_plus"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_bell_probs",
                    name="Bell Distribution (50% 00 / 50% 11)",
                    visibility="visible",
                    description="Verify P(00)=0.50, P(11)=0.50.",
                    target_probs_wire={"00": 0.5, "11": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_bell_phase_purity",
                    name="Hidden Bell Statevector & Purity",
                    visibility="hidden",
                    description="Verify |Phi+> phase and reduced purity < 0.6.",
                    target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
                    require_entangled=True,
                ),
            ),
            solution_explanation="H(0) followed by CX(0, 1) produces (|00> + |11>)/sqrt(2), so measurements always agree.",
        ),
    ),
    _task(
        task_id="task_bell_psi_minus",
        title="Build the |Psi-> Singlet Bell State",
        concept_id="entanglement",
        secondary_concepts=["quantum_interference", "quantum_circuits"],
        difficulty=3,
        task_type="circuit",
        category="circuit_construction",
        prompt="Create the singlet Bell state |Psi-> = (|01> - |10>)/sqrt(2) on 2 qubits and measure both.",
        expected_behavior="Anti-correlated 01/10 distribution with negative singlet relative phase.",
        evaluation_criteria=["2 qubits", "Singlet |Psi-> fidelity >= 0.99", "Entangled reduced state"],
        hints=[
            "To get anti-correlated outcomes (01 and 10), one qubit needs an X flip relative to |Phi+>.",
            "To get the minus phase, prepare control q[0] in |-> using X(0) then H(0).",
            "Place X(0) and X(1) at layer 0, H(0) at layer 1, and CX(0, 1) at layer 2.",
        ],
        estimated_minutes=6,
        starter_circuit=_circuit(2, 2, [], [(0, 0), (1, 1)], "task_bell_psi_minus"),
        starter_code="circuit = QuantumCircuit(2, 2)\n# Prepare |Psi-> singlet state\ncircuit.measure([0, 1], [0, 1])\n",
        verification=TaskVerificationSpec(
            target_state_wire={"01": _INV_SQRT2, "10": -_INV_SQRT2},
            target_probs_wire={"01": 0.5, "10": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            reference_circuit=_circuit(
                2, 2, [("x", [0], [], 0), ("x", [1], [], 0), ("h", [0], [], 1), ("cx", [0, 1], [], 2)], [(0, 0), (1, 1)], "task_bell_psi_minus"
            ),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_psi_minus_probs",
                    name="Anti-Correlated Distribution (01 / 10)",
                    visibility="visible",
                    description="Check P(01)=0.50, P(10)=0.50.",
                    target_probs_wire={"01": 0.5, "10": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_psi_minus_sv",
                    name="Hidden Singlet Phase & Purity",
                    visibility="hidden",
                    description="Distinguish |Psi-> from |Psi+> via exact complex overlap.",
                    target_state_wire={"01": _INV_SQRT2, "10": -_INV_SQRT2},
                    require_entangled=True,
                ),
            ),
            solution_explanation="Preparing q[0] in |-> and q[1] in |1>, then applying CX(0, 1), produces (|01> - |10>)/sqrt(2).",
        ),
    ),
    _task(
        task_id="task_entanglement_correlation_quiz",
        title="Reduced States & Bell Correlation",
        concept_id="entanglement",
        secondary_concepts=["quantum_measurement"],
        difficulty=2,
        task_type="assessment",
        category="conceptual",
        prompt=(
            "In the Bell state |Phi+> = (|00> + |11>)/sqrt(2), what is the reduced state of qubit 0 alone "
            "on the Bloch sphere before looking at qubit 1?"
        ),
        expected_behavior="Identify maximally mixed reduced state (Bloch radius r = 0).",
        evaluation_criteria=["Correct option selected"],
        hints=[
            "Tracing out qubit 1 leaves qubit 0 with 50% |0> and 50% |1> and zero single-qubit coherence.",
            "Only pure product states lie on the surface of the Bloch sphere (r = 1).",
            "A maximally mixed state sits at the center of the Bloch sphere (r = 0).",
        ],
        estimated_minutes=3,
        assessment_options=[
            "Pure |+> state on the X axis (r = 1)",
            "Pure |0> state at the north pole (r = 1)",
            "Maximally mixed state at the center of the Bloch sphere (r = 0)",
            "Pure |1> state at the south pole (r = 1)",
        ],
        verification=TaskVerificationSpec(
            correct_option_index=2,
            distractor_misconceptions=((0, "missing_entanglement_product_state"),),
            solution_explanation="Each qubit of a maximally entangled Bell pair has reduced density matrix I/2 (Bloch radius r = 0).",
        ),
    ),
    _task(
        task_id="task_z_phase_interference",
        title="Constructive Interference via H-Z-H",
        concept_id="quantum_interference",
        secondary_concepts=["superposition", "quantum_gates"],
        difficulty=2,
        task_type="circuit",
        category="gate_exercise",
        prompt=(
            "Flip |0> to |1> using quantum interference without any X gate: "
            "use H and Z gates on qubit 0 and measure q[0] -> c[0]."
        ),
        expected_behavior="Deterministic |1> output without using an X gate.",
        evaluation_criteria=["State fidelity with |1> >= 0.99", "Forbidden gate 'x' absent", "Max depth <= 4"],
        hints=[
            "Remember the Hadamard conjugation identity H Z H = X.",
            "H converts |0> -> |+>, then Z flips the relative phase to |->.",
            "Place H at layer 0, Z at layer 1, and a second H at layer 2 on q[0].",
        ],
        estimated_minutes=5,
        starter_circuit=_circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], "task_z_phase_interference"),
        starter_code="circuit = QuantumCircuit(1, 1)\ncircuit.h(0)\n# Add Z and H without using X\ncircuit.measure(0, 0)\n",
        verification=TaskVerificationSpec(
            target_state_wire={"1": 1.0},
            target_probs_wire={"1": 1.0},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h", "z"),
            forbidden_gates=("x",),
            max_depth=4,
            reference_circuit=_circuit(1, 1, [("h", [0], [], 0), ("z", [0], [], 1), ("h", [0], [], 2)], [(0, 0)], "task_z_phase_interference"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_hzh_1",
                    name="Interference Output |1>",
                    visibility="visible",
                    description="Check P(1)=1.0 without using X.",
                    target_probs_wire={"1": 1.0},
                ),
                TestCaseSpec(
                    case_id="hid_hzh_inv",
                    name="Hidden Identity Check on |1> Input",
                    visibility="hidden",
                    description="Verify HZH flips |1> back to |0> too (unitary X equivalence).",
                    initial_gates=(Gate(name="x", qubits=[0], params=[], layer=0),),
                    target_state_wire={"0": 1.0},
                ),
            ),
            solution_explanation="Because HZH = X, the relative phase flip by Z interferes constructively on |1>.",
        ),
    ),
    _task(
        task_id="task_relative_phase_quiz",
        title="Relative Phase vs Global Phase",
        concept_id="quantum_interference",
        secondary_concepts=["superposition"],
        difficulty=2,
        task_type="assessment",
        category="conceptual",
        prompt=(
            "When does a Pauli-Z gate change the measurement probabilities of a subsequent Hadamard gate?"
        ),
        expected_behavior="Identify that relative phase between |0> and |1> drives interference.",
        evaluation_criteria=["Correct option selected"],
        hints=[
            "Compare applying Z to |1> versus applying Z to |+>.",
            "On |1>, Z multiplies the entire vector by -1 (an unobservable global phase).",
            "In a superposition with both |0> and |1> amplitudes, Z creates a relative phase that alters H interference.",
        ],
        estimated_minutes=3,
        assessment_options=[
            "Always, regardless of the input state",
            "Only when the qubit is in a superposition with nonzero |0> and |1> amplitudes",
            "Never, because Z only changes phase",
            "Only when two qubits are entangled",
        ],
        verification=TaskVerificationSpec(
            correct_option_index=1,
            distractor_misconceptions=((2, "phase_interference_misunderstanding"),),
            solution_explanation="In a superposition a|0> + b|1>, Z introduces a relative phase (-1) on |1>, altering interference after H.",
        ),
    ),
    _task(
        task_id="task_deutsch_balanced_oracle",
        title="Deutsch's Algorithm (Balanced Oracle)",
        concept_id="quantum_algorithms",
        secondary_concepts=["quantum_interference", "entanglement"],
        difficulty=4,
        task_type="circuit",
        category="algorithm",
        prompt=(
            "Implement Deutsch's algorithm for the balanced oracle U_f = CX(0, 1): "
            "initialize ancilla q[1] in |->, put q[0] in |+>, apply CX(0, 1), and apply H(0) "
            "so q[0] deterministically reads |1> while q[1] remains in |->."
        ),
        expected_behavior="Query qubit q[0] reads |1> deterministically with ancilla q[1] in |->.",
        evaluation_criteria=["Uses H and CX", "State fidelity with |1>|-> >= 0.99", "Both qubits measured"],
        hints=[
            "The starter circuit already initializes q[0] in |+> and q[1] in |->.",
            "Apply the balanced oracle CX(0, 1) so phase kickback flips q[0] from |+> to |->.",
            "Apply a final H(0) after CX(0, 1) to convert |-> to |1> on q[0].",
        ],
        estimated_minutes=8,
        starter_circuit=_circuit(
            2,
            2,
            [("x", [1], [], 0), ("h", [0], [], 1), ("h", [1], [], 1)],
            [(0, 0), (1, 1)],
            "task_deutsch_balanced_oracle",
        ),
        starter_code=(
            "circuit = QuantumCircuit(2, 2)\n"
            "circuit.x(1)\n"
            "circuit.h(0)\n"
            "circuit.h(1)\n"
            "# Apply balanced oracle CX(0, 1) and final H(0)\n"
            "circuit.measure([0, 1], [0, 1])\n"
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"10": _INV_SQRT2, "11": -_INV_SQRT2},
            target_probs_wire={"10": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            reference_circuit=_circuit(
                2,
                2,
                [("x", [1], [], 0), ("h", [0], [], 1), ("h", [1], [], 1), ("cx", [0, 1], [], 2), ("h", [0], [], 3)],
                [(0, 0), (1, 1)],
                "task_deutsch_balanced_oracle",
            ),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_deutsch_probs",
                    name="Balanced Query Readout q[0]=1",
                    visibility="visible",
                    description="Check P(10)=0.50 and P(11)=0.50.",
                    target_probs_wire={"10": 0.5, "11": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_deutsch_sv",
                    name="Hidden Phase-Kickback State |1>|->",
                    visibility="hidden",
                    description="Verify exact phase-kickback statevector |1> ⊗ |->.",
                    target_state_wire={"10": _INV_SQRT2, "11": -_INV_SQRT2},
                ),
            ),
            solution_explanation="Phase kickback flips q[0] from |+> to |-> during CX(0,1), and final H(0) maps it deterministically to |1>.",
        ),
    ),
    _task(
        task_id="task_ghz_3_qubit",
        title="Construct a 3-Qubit GHZ State",
        concept_id="quantum_algorithms",
        secondary_concepts=["entanglement"],
        difficulty=3,
        task_type="circuit",
        category="algorithm",
        prompt="Prepare the 3-qubit GHZ state (|000> + |111>)/sqrt(2) and measure all 3 qubits.",
        expected_behavior="50% |000>, 50% |111>, genuine 3-qubit entanglement.",
        evaluation_criteria=["3 qubits", "State fidelity with GHZ >= 0.99", "All 3 qubits measured"],
        hints=[
            "First prepare a 2-qubit Bell state on q[0] and q[1] with H(0) and CX(0, 1).",
            "Extend the entanglement to q[2] using a second CNOT controlled by q[0] or q[1].",
            "Place H(0) at layer 0, CX(0, 1) at layer 1, and CX(0, 2) at layer 2.",
        ],
        estimated_minutes=6,
        starter_circuit=_circuit(3, 3, [], [(0, 0), (1, 1), (2, 2)], "task_ghz_3_qubit"),
        starter_code="circuit = QuantumCircuit(3, 3)\n# Prepare 3-qubit GHZ state\ncircuit.measure([0, 1, 2], [0, 1, 2])\n",
        verification=TaskVerificationSpec(
            target_state_wire={"000": _INV_SQRT2, "111": _INV_SQRT2},
            target_probs_wire={"000": 0.5, "111": 0.5},
            num_qubits=3,
            require_measurement=True,
            required_gates=("h", "cx"),
            reference_circuit=_circuit(
                3, 3, [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2)], [(0, 0), (1, 1), (2, 2)], "task_ghz_3_qubit"
            ),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_ghz_probs",
                    name="GHZ Correlation (000 / 111)",
                    visibility="visible",
                    description="Check P(000)=0.50 and P(111)=0.50.",
                    target_probs_wire={"000": 0.5, "111": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_ghz_purity",
                    name="Hidden 3-Qubit Entanglement Check",
                    visibility="hidden",
                    description="Verify exact GHZ complex statevector and entangled reduced state.",
                    target_state_wire={"000": _INV_SQRT2, "111": _INV_SQRT2},
                    require_entangled=True,
                ),
            ),
            solution_explanation="H(0), CX(0, 1), CX(0, 2) correlates all three qubits into (|000> + |111>)/sqrt(2).",
        ),
    ),
    _task(
        task_id="task_optimize_redundant_bell",
        title="Optimize Redundant Gates in Bell Circuit",
        concept_id="circuit_optimization",
        secondary_concepts=["entanglement", "quantum_circuits"],
        difficulty=3,
        task_type="circuit",
        category="optimization",
        prompt=(
            "The starter circuit creates |Phi+> inefficiently via H-H-H on q[0] and X-X on q[1] before CX(0, 1). "
            "Simplify it to an equivalent |Phi+> circuit using at most 2 gates, at most 1 CNOT, and depth <= 2."
        ),
        expected_behavior="Equivalent |Phi+> state using <= 2 gates and depth <= 2.",
        evaluation_criteria=["Max 2 gates", "Max 1 CNOT", "Max depth 2", "|Phi+> fidelity >= 0.99"],
        hints=[
            "Adjacent identical Clifford gates cancel out: H*H = I and X*X = I.",
            "Canceling H*H leaves one H on q[0], and X*X on q[1] disappears completely.",
            "Keep only H(0) at layer 0 and CX(0, 1) at layer 1.",
        ],
        estimated_minutes=5,
        starter_circuit=_circuit(
            2,
            2,
            [
                ("h", [0], [], 0),
                ("h", [0], [], 1),
                ("h", [0], [], 2),
                ("x", [1], [], 0),
                ("x", [1], [], 1),
                ("cx", [0, 1], [], 3),
            ],
            [(0, 0), (1, 1)],
            "task_optimize_redundant_bell",
        ),
        starter_code=(
            "circuit = QuantumCircuit(2, 2)\n"
            "# Optimize redundant gates down to <= 2 gates\n"
            "circuit.h(0)\ncircuit.h(0)\ncircuit.h(0)\n"
            "circuit.x(1)\ncircuit.x(1)\n"
            "circuit.cx(0, 1)\n"
            "circuit.measure([0, 1], [0, 1])\n"
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
            target_probs_wire={"00": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            max_gates=2,
            max_cnots=1,
            max_depth=2,
            reference_circuit=_circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_optimize_redundant_bell"),
            test_cases=(
                TestCaseSpec(
                    case_id="vis_opt_bell",
                    name="Equivalent Bell State Output",
                    visibility="visible",
                    description="Check P(00)=0.50 and P(11)=0.50.",
                    target_probs_wire={"00": 0.5, "11": 0.5},
                ),
                TestCaseSpec(
                    case_id="hid_opt_depth",
                    name="Hidden Depth & CNOT Budget",
                    visibility="hidden",
                    description="Enforce gate count <= 2, CNOT <= 1, depth <= 2, and exact |Phi+> fidelity.",
                    target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
                    require_entangled=True,
                ),
            ),
            solution_explanation="Canceling inverse pairs H^2=I and X^2=I compresses 6 gates down to 2 gates (H(0), CX(0,1)).",
        ),
    ),
    _task(
        task_id="task_optimize_cnot_depth_quiz",
        title="Why CNOT & Depth Reduction Matter",
        concept_id="circuit_optimization",
        secondary_concepts=["quantum_gates"],
        difficulty=3,
        task_type="assessment",
        category="optimization",
        prompt=(
            "When running circuits under depolarizing noise, why does reducing CNOT count and circuit depth "
            "usually improve Hellinger fidelity?"
        ),
        expected_behavior="Connect shallower depth and fewer 2-qubit gates to lower noise accumulation.",
        evaluation_criteria=["Correct option selected"],
        hints=[
            "Consider how depolarizing error applies on each gate and circuit layer.",
            "Two-qubit entangling gates carry higher noise rates than single-qubit rotations.",
            "Fewer gates and shallower depth accumulate less gate error and decoherence.",
        ],
        estimated_minutes=3,
        assessment_options=[
            "Fewer gates and shallower depth accumulate less gate noise and decoherence",
            "Shorter circuits automatically increase the number of Aer shots",
            "Eliminating CNOT gates converts all quantum states into classical bits",
            "Circuit depth only changes visual drawing layout and never affects noise",
        ],
        verification=TaskVerificationSpec(
            correct_option_index=0,
            distractor_misconceptions=((3, "unoptimized_redundant_gates"),),
            solution_explanation="Each noisy gate and circuit layer compounds error; minimizing depth and CNOTs preserves state fidelity.",
        ),
    ),
)

TASKS_BY_ID: dict[str, InternalTaskSpec] = {t.summary.task_id: t for t in TASKS}


def get_downstream_concept_counts() -> dict[str, int]:
    """Count how many downstream concepts transitively depend on each concept."""
    dependents: dict[str, set[str]] = {c.concept_id: set() for c in CONCEPTS}
    changed = True
    while changed:
        changed = False
        for concept in CONCEPTS:
            for prereq in concept.prerequisites:
                before = len(dependents[prereq])
                dependents[prereq].add(concept.concept_id)
                dependents[prereq].update(dependents[concept.concept_id])
                if len(dependents[prereq]) > before:
                    changed = True
    return {cid: len(deps) for cid, deps in dependents.items()}


def get_curriculum_response(extra_tasks: list[TaskSpecSummary] | None = None) -> CurriculumResponse:
    all_tasks = [t.to_public_summary(expose_hints=False) for t in TASKS]
    if extra_tasks:
        all_tasks.extend(
            t.model_copy(update={"hints": [], "hint_count": t.hint_count or len(t.hints)})
            for t in extra_tasks
        )
    return CurriculumResponse(
        concepts=list(CONCEPTS),
        tasks=all_tasks,
    )
