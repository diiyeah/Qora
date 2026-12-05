"""Structured 9-concept Quantum Computing curriculum and curated task specifications."""

from dataclasses import dataclass
import math
from typing import Mapping

from packages.schema.adaptive import ConceptSpec, CurriculumResponse, TaskSpecSummary
from packages.schema.models import Circuit


@dataclass(frozen=True)
class TaskVerificationSpec:
    """Internal verification rules for circuit, code, and assessment tasks."""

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


@dataclass(frozen=True)
class InternalTaskSpec:
    summary: TaskSpecSummary
    verification: TaskVerificationSpec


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


TASKS: tuple[InternalTaskSpec, ...] = (
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_bit_flip_x",
            title="Prepare Computational Basis |1>",
            concept_id="qubits_and_states",
            secondary_concepts=[],
            difficulty=1,
            task_type="circuit",
            category="circuit_construction",
            prompt="Apply an X gate to qubit 0 to transform |0> into |1>, and measure qubit 0 into classical bit 0.",
            hints=[
                "Drag the X gate onto qubit wire q[0] at layer 0.",
                "Drag MEASURE onto q[0] so the measurement outcome is recorded in c[0].",
            ],
            estimated_minutes=3,
            starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_bit_flip_x"),
            starter_code="circuit = QuantumCircuit(1, 1)\n# Add X gate on qubit 0\ncircuit.measure(0, 0)\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"1": 1.0},
            target_probs_wire={"1": 1.0},
            num_qubits=1,
            require_measurement=True,
            required_gates=("x",),
            solution_explanation="X maps |0> to |1>, yielding 100% probability of measuring '1'.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Qubit 0 corresponds to the leftmost bit in Qora's output strings.",
                "Only qubit 0 was flipped from 0 to 1; qubit 1 remains 0.",
            ],
            estimated_minutes=2,
            assessment_options=["00", "01", "10", "11"],
        ),
        verification=TaskVerificationSpec(
            correct_option_index=2,
            distractor_misconceptions=((1, "basis_wire_ordering_confusion"),),
            solution_explanation="With qubit 0 on the left, X(q0) flips q0 to 1 while q1 stays 0, producing '10'.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_hadamard_plus",
            title="Create Equal Superposition |+>",
            concept_id="superposition",
            secondary_concepts=[],
            difficulty=1,
            task_type="circuit",
            category="circuit_construction",
            prompt="Apply a Hadamard (H) gate to qubit 0 to prepare |+> = (|0> + |1>)/sqrt(2), and measure q[0] -> c[0].",
            hints=[
                "The Hadamard gate H maps |0> to an equal superposition of |0> and |1>.",
                "Ensure qubit 0 has a measurement to classical bit 0.",
            ],
            estimated_minutes=3,
            starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_hadamard_plus"),
            starter_code="circuit = QuantumCircuit(1, 1)\n# Prepare |+> superposition\ncircuit.measure(0, 0)\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"0": _INV_SQRT2, "1": _INV_SQRT2},
            target_probs_wire={"0": 0.5, "1": 0.5},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h",),
            solution_explanation="H|0> = (|0> + |1>)/sqrt(2) gives a 50/50 probability split.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_minus_state_superposition",
            title="Prepare the |-> Superposition State",
            concept_id="superposition",
            secondary_concepts=["quantum_interference"],
            difficulty=2,
            task_type="circuit",
            category="circuit_construction",
            prompt="Prepare the state |-> = (|0> - |1>)/sqrt(2) on 1 qubit and measure q[0] -> c[0].",
            hints=[
                "Applying H to |1> produces |->, or applying Z after H flips the phase of |1>.",
                "Place X at layer 0 and H at layer 1 on q[0].",
            ],
            estimated_minutes=4,
            starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_minus_state_superposition"),
            starter_code="circuit = QuantumCircuit(1, 1)\n# Prepare |-> state\ncircuit.measure(0, 0)\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"0": _INV_SQRT2, "1": -_INV_SQRT2},
            target_probs_wire={"0": 0.5, "1": 0.5},
            num_qubits=1,
            require_measurement=True,
            solution_explanation="H(X|0>) = H|1> = (|0> - |1>)/sqrt(2), matching |-> with negative relative phase.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Consider what happens if you apply another Hadamard gate H to |+> versus to a classical 50/50 mixture.",
                "Coherent relative phases allow quantum interference back into deterministic |0>.",
            ],
            estimated_minutes=2,
            assessment_options=[
                "There is no difference; superposition just means we do not know which bit value it already holds",
                "Amplitudes carry relative phase that interferes under subsequent gates like H(|+>) = |0>",
                "Measurement of |+> always returns 0 without randomness",
                "Superposition duplicates the qubit into two classical registers",
            ],
        ),
        verification=TaskVerificationSpec(
            correct_option_index=1,
            distractor_misconceptions=(
                (0, "superposition_as_classical_state"),
                (2, "measurement_determinism_fallacy"),
            ),
            solution_explanation="Superposition is a coherent linear combination of amplitudes capable of interference, unlike classical ignorance.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Apply `circuit.h(0)` before `circuit.measure(0, 0)`.",
                "Ensure the variable is named `circuit`.",
            ],
            estimated_minutes=4,
            starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_measure_superposition_code"),
            starter_code="circuit = QuantumCircuit(1, 1)\ncircuit.h(0)\ncircuit.measure(0, 0)\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"0": _INV_SQRT2, "1": _INV_SQRT2},
            target_probs_wire={"0": 0.5, "1": 0.5},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h",),
            solution_explanation="Measuring H|0> collapses |+> to 0 or 1 with 50% Born-rule probability each.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Probabilities |alpha|^2 = 0.5 and |beta|^2 = 0.5 govern independent random samples.",
                "Statistical sampling fluctuates around 50/50 rather than returning only 0 or exact 50/50 guarantees.",
            ],
            estimated_minutes=2,
            assessment_options=[
                "Always '0' on every shot because the qubit started in |0>",
                "Approximately 50 counts of '0' and 50 counts of '1', with sampling variance",
                "Guaranteed exact 50 '0's and 50 '1's on every 100-shot run",
                "No classical outcome until a CNOT gate is added",
            ],
        ),
        verification=TaskVerificationSpec(
            correct_option_index=1,
            distractor_misconceptions=((0, "measurement_determinism_fallacy"),),
            solution_explanation="Each shot samples 0 or 1 with probability 0.5, yielding ~50/50 counts with binomial variance.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "RY(theta)|0> = cos(theta/2)|0> + sin(theta/2)|1>.",
                "For cos^2(theta/2) = 0.25, cos(theta/2) = 0.5, so theta = 2*pi/3 (~2.0944 rad).",
            ],
            estimated_minutes=6,
            starter_circuit=_circuit(1, 1, [], [(0, 0)], "task_ry_biased_superposition"),
            starter_code="import math\ncircuit = QuantumCircuit(1, 1)\n# Add RY rotation\ncircuit.measure(0, 0)\n",
        ),
        verification=TaskVerificationSpec(
            target_probs_wire={"0": 0.25, "1": 0.75},
            num_qubits=1,
            require_measurement=True,
            required_gates=("ry",),
            solution_explanation="RY(2*pi/3)|0> yields cos^2(pi/3) = 0.25 for |0> and sin^2(pi/3) = 0.75 for |1>.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_cnot_control_flip",
            title="Controlled-NOT (CX) Target Flip",
            concept_id="quantum_gates",
            secondary_concepts=["qubits_and_states"],
            difficulty=2,
            task_type="circuit",
            category="gate_exercise",
            prompt="Use X and CX (control=0, target=1) to prepare |11> from |00>, and measure both qubits.",
            hints=[
                "Flip control qubit q[0] to |1> first using X.",
                "Apply CX with control 0 and target 1 so q[1] flips to |1> as well.",
            ],
            estimated_minutes=4,
            starter_circuit=_circuit(2, 2, [], [(0, 0), (1, 1)], "task_cnot_control_flip"),
            starter_code="circuit = QuantumCircuit(2, 2)\n# Flip control q0 and apply CX(0, 1)\ncircuit.measure([0, 1], [0, 1])\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"11": 1.0},
            target_probs_wire={"11": 1.0},
            num_qubits=2,
            require_measurement=True,
            required_gates=("cx",),
            solution_explanation="X(0) prepares |10>, and CX(0, 1) flips target q[1] because control q[0]=1, yielding |11>.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "A SWAP gate between q[0] and q[1] exchanges their amplitudes.",
                "Apply SWAP(0, 1) at layer 1 after X(0) at layer 0.",
            ],
            estimated_minutes=4,
            starter_circuit=_circuit(2, 2, [("x", [0], [], 0)], [(0, 0), (1, 1)], "task_swap_qubits"),
            starter_code="circuit = QuantumCircuit(2, 2)\ncircuit.x(0)\n# Swap q0 and q1\ncircuit.measure([0, 1], [0, 1])\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"01": 1.0},
            target_probs_wire={"01": 1.0},
            num_qubits=2,
            require_measurement=True,
            min_gates=2,
            solution_explanation="Applying SWAP(0, 1) to X(0)|00> = |10> moves the |1> excitation to q[1], yielding |01>.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "In |00>, CX(0, 1) does nothing because control q[0] is |0>.",
                "Delete the out-of-order gates or place H(0) at layer 0 and CX(0, 1) at layer 1.",
            ],
            estimated_minutes=4,
            starter_circuit=_circuit(
                2, 2, [("cx", [0, 1], [], 0), ("h", [0], [], 1)], [(0, 0), (1, 1)], "task_debug_cnot_order"
            ),
            starter_code="circuit = QuantumCircuit(2, 2)\n# Bug: CX runs before H\ncircuit.cx(0, 1)\ncircuit.h(0)\ncircuit.measure([0, 1], [0, 1])\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
            target_probs_wire={"00": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            solution_explanation="Quantum gates do not generally commute; H(0) must precede CX(0, 1) to entangle the control superposition.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_bell_phi_plus",
            title="Build the |Phi+> Bell State",
            concept_id="entanglement",
            secondary_concepts=["superposition", "quantum_circuits"],
            difficulty=2,
            task_type="circuit",
            category="circuit_construction",
            prompt="Create the maximally entangled Bell state |Phi+> = (|00> + |11>)/sqrt(2) and measure both qubits.",
            hints=[
                "First put control qubit q[0] into superposition using H.",
                "Then entangle q[0] and q[1] with CX(0, 1).",
            ],
            estimated_minutes=4,
            starter_circuit=_circuit(2, 2, [], [(0, 0), (1, 1)], "task_bell_phi_plus"),
            starter_code="circuit = QuantumCircuit(2, 2)\n# Prepare Bell state |Phi+>\ncircuit.measure([0, 1], [0, 1])\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
            target_probs_wire={"00": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            solution_explanation="H(0) followed by CX(0, 1) produces (|00> + |11>)/sqrt(2), so measurements always agree.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_bell_psi_minus",
            title="Build the |Psi-> Singlet Bell State",
            concept_id="entanglement",
            secondary_concepts=["quantum_interference", "quantum_circuits"],
            difficulty=3,
            task_type="circuit",
            category="circuit_construction",
            prompt="Create the singlet Bell state |Psi-> = (|01> - |10>)/sqrt(2) on 2 qubits and measure both.",
            hints=[
                "To get anti-correlated bits (01 and 10), flip q[1] with X before or after CX(0, 1).",
                "To get the minus relative phase, start q[0] in |1> (X then H -> |->) before CX(0, 1).",
            ],
            estimated_minutes=6,
            starter_circuit=_circuit(2, 2, [], [(0, 0), (1, 1)], "task_bell_psi_minus"),
            starter_code="circuit = QuantumCircuit(2, 2)\n# Prepare |Psi-> singlet state\ncircuit.measure([0, 1], [0, 1])\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"01": _INV_SQRT2, "10": -_INV_SQRT2},
            target_probs_wire={"01": 0.5, "10": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            solution_explanation="Preparing q[0] in |-> and q[1] in |1>, then applying CX(0, 1), produces (|01> - |10>)/sqrt(2).",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Tracing out qubit 1 leaves qubit 0 with 50% probability of |0> and 50% of |1> with zero coherence.",
                "A maximally mixed single-qubit state lies at the center of the Bloch sphere (purity radius r = 0).",
            ],
            estimated_minutes=3,
            assessment_options=[
                "Pure |+> state on the X axis (r = 1)",
                "Pure |0> state at the north pole (r = 1)",
                "Maximally mixed state at the center of the Bloch sphere (r = 0)",
                "Pure |1> state at the south pole (r = 1)",
            ],
        ),
        verification=TaskVerificationSpec(
            correct_option_index=2,
            distractor_misconceptions=((0, "missing_entanglement_product_state"),),
            solution_explanation="Each qubit of a maximally entangled Bell pair has reduced density matrix I/2 (Bloch radius r = 0).",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "H converts |0> -> |+>, Z flips |+> -> |->, and a second H maps |-> -> |1>.",
                "Place H at layer 0, Z at layer 1, and H at layer 2 on q[0].",
            ],
            estimated_minutes=5,
            starter_circuit=_circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], "task_z_phase_interference"),
            starter_code="circuit = QuantumCircuit(1, 1)\ncircuit.h(0)\n# Add Z and H without using X\ncircuit.measure(0, 0)\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"1": 1.0},
            target_probs_wire={"1": 1.0},
            num_qubits=1,
            require_measurement=True,
            required_gates=("h", "z"),
            forbidden_gates=("x",),
            solution_explanation="Because HZH = X, the relative phase flip by Z interferes constructively on |1>.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Compare applying Z to |1> (computational basis) vs |+> (superposition).",
                "A global phase cannot interfere, whereas a relative phase between |0> and |1> can.",
            ],
            estimated_minutes=3,
            assessment_options=[
                "Always, regardless of the input state",
                "Only when the qubit is in a superposition with nonzero |0> and |1> amplitudes",
                "Never, because Z only changes phase",
                "Only when two qubits are entangled",
            ],
        ),
        verification=TaskVerificationSpec(
            correct_option_index=1,
            distractor_misconceptions=((2, "phase_interference_misunderstanding"),),
            solution_explanation="In a superposition a|0> + b|1>, Z introduces a relative phase (-1) on |1>, altering interference after H.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Prepare q[1] in |-> using X(1) followed by H(1) (at layers 0 and 1).",
                "Apply H(0) before CX(0, 1), then apply H(0) after CX(0, 1) to interfere phase kickback.",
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
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"10": _INV_SQRT2, "11": -_INV_SQRT2},
            target_probs_wire={"10": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            required_gates=("h", "cx"),
            solution_explanation="Phase kickback flips q[0] from |+> to |-> during CX(0,1), and final H(0) maps it deterministically to |1>.",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_ghz_3_qubit",
            title="Construct a 3-Qubit GHZ State",
            concept_id="quantum_algorithms",
            secondary_concepts=["entanglement"],
            difficulty=3,
            task_type="circuit",
            category="algorithm",
            prompt="Prepare the 3-qubit GHZ state (|000> + |111>)/sqrt(2) and measure all 3 qubits.",
            hints=[
                "Start with H(0) and CX(0, 1) just like the |Phi+> Bell state.",
                "Add a second entangling CX(0, 2) or CX(1, 2) to correlate q[2] with q[0] and q[1].",
            ],
            estimated_minutes=6,
            starter_circuit=_circuit(3, 3, [], [(0, 0), (1, 1), (2, 2)], "task_ghz_3_qubit"),
            starter_code="circuit = QuantumCircuit(3, 3)\n# Prepare 3-qubit GHZ state\ncircuit.measure([0, 1, 2], [0, 1, 2])\n",
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"000": _INV_SQRT2, "111": _INV_SQRT2},
            target_probs_wire={"000": 0.5, "111": 0.5},
            num_qubits=3,
            require_measurement=True,
            required_gates=("h", "cx"),
            solution_explanation="H(0), CX(0, 1), CX(0, 2) correlates all three qubits into (|000> + |111>)/sqrt(2).",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
            task_id="task_optimize_redundant_bell",
            title="Optimize Redundant Gates in Bell Circuit",
            concept_id="circuit_optimization",
            secondary_concepts=["entanglement", "quantum_circuits"],
            difficulty=3,
            task_type="circuit",
            category="optimization",
            prompt=(
                "The starter circuit creates |Phi+> inefficiently via H-H-H on q[0] and X-X on q[1] before CX(0, 1). "
                "Simplify it to an equivalent |Phi+> circuit using at most 2 gates and at most 1 CNOT."
            ),
            hints=[
                "H*H = I and X*X = I, so adjacent identical Clifford pairs cancel out!",
                "Remove two H gates on q[0] and both X gates on q[1], leaving just H(0) and CX(0, 1).",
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
        ),
        verification=TaskVerificationSpec(
            target_state_wire={"00": _INV_SQRT2, "11": _INV_SQRT2},
            target_probs_wire={"00": 0.5, "11": 0.5},
            num_qubits=2,
            require_measurement=True,
            max_gates=2,
            max_cnots=1,
            solution_explanation="Canceling inverse pairs H^2=I and X^2=I compresses 6 gates down to 2 gates (H(0), CX(0,1)).",
        ),
    ),
    InternalTaskSpec(
        summary=TaskSpecSummary(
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
            hints=[
                "Two-qubit entangling gates typically have higher error rates and longer execution times.",
                "Shorter depth reduces idle decoherence and cumulative gate error.",
            ],
            estimated_minutes=3,
            assessment_options=[
                "Fewer gates and shallower depth accumulate less gate noise and decoherence",
                "Shorter circuits automatically increase the number of Aer shots",
                "Eliminating CNOT gates converts all quantum states into classical bits",
                "Circuit depth only changes visual drawing layout and never affects noise",
            ],
        ),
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
    all_tasks = [t.summary for t in TASKS]
    if extra_tasks:
        all_tasks.extend(extra_tasks)
    return CurriculumResponse(
        concepts=list(CONCEPTS),
        tasks=all_tasks,
    )
