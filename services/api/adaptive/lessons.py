"""Structured 9-concept Quantum Computing lessons (Feature Group A1)."""

from dataclasses import dataclass

from packages.schema.adaptive import (
    ExperienceLevel,
    LessonFormula,
    LessonQuizQuestionPublic,
    LessonSpecPublic,
)
from packages.schema.models import Circuit


@dataclass(frozen=True)
class InternalQuizQuestion:
    question_id: str
    prompt: str
    options: tuple[str, ...]
    correct_index: int
    explanation: str


@dataclass(frozen=True)
class InternalLessonSpec:
    lesson_id: str
    concept_id: str
    title: str
    difficulty_tier: ExperienceLevel
    estimated_minutes: int
    learning_objectives: tuple[str, ...]
    concept_explanation: str
    mathematical_formulas: tuple[LessonFormula, ...]
    interactive_experiment_id: str
    demo_circuit: Circuit
    demo_explanation: str
    quiz_questions: tuple[InternalQuizQuestion, ...]
    practice_task_id: str

    def to_public(self) -> LessonSpecPublic:
        return LessonSpecPublic(
            lesson_id=self.lesson_id,
            concept_id=self.concept_id,
            title=self.title,
            difficulty_tier=self.difficulty_tier,
            estimated_minutes=self.estimated_minutes,
            learning_objectives=list(self.learning_objectives),
            concept_explanation=self.concept_explanation,
            mathematical_formulas=list(self.mathematical_formulas),
            interactive_experiment_id=self.interactive_experiment_id,
            demo_circuit=self.demo_circuit,
            demo_explanation=self.demo_explanation,
            quiz_questions=[
                LessonQuizQuestionPublic(
                    question_id=q.question_id,
                    prompt=q.prompt,
                    options=list(q.options),
                )
                for q in self.quiz_questions
            ],
            practice_task_id=self.practice_task_id,
        )


def _demo_circuit(
    num_qubits: int,
    num_clbits: int,
    gates: list[tuple[str, list[int], list[float], int]],
    measurements: list[tuple[int, int]],
    lesson_id: str,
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
            "metadata": {"framework": "qiskit", "task_id": lesson_id},
        }
    )


LESSONS: tuple[InternalLessonSpec, ...] = (
    InternalLessonSpec(
        lesson_id="lesson_qubits_and_states",
        concept_id="qubits_and_states",
        title="1. Qubits, Basis States & Wire Ordering",
        difficulty_tier="beginner",
        estimated_minutes=8,
        learning_objectives=(
            "Represent single-qubit computational basis states |0> and |1> as 2D complex column vectors.",
            "Apply Pauli-X bit flips and interpret Qora's left-to-right qubit wire convention.",
        ),
        concept_explanation=(
            "Unlike a classical bit restricted strictly to 0 or 1, a qubit state |psi> is a unit vector in a 2D complex Hilbert space C^2. "
            "In Qora's multi-qubit readout strings, qubit 0 is displayed on the far left (q[0] q[1] ...), and Pauli-X acts as the quantum NOT gate swapping |0> and |1>."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Normalized Qubit State",
                expression="|psi> = alpha|0> + beta|1>,   |alpha|^2 + |beta|^2 = 1",
                interpretation="alpha and beta are complex probability amplitudes whose squared magnitudes sum to 1.",
            ),
            LessonFormula(
                title="Pauli-X Matrix",
                expression="X = [[0, 1], [1, 0]]   =>   X|0> = |1>,  X|1> = |0>",
                interpretation="Rotates the Bloch vector by pi radians around the X axis, flipping |0> to |1>.",
            ),
        ),
        interactive_experiment_id="bloch_sphere",
        demo_circuit=_demo_circuit(2, 2, [("x", [0], [], 0)], [(0, 0), (1, 1)], "lesson_qubits_and_states"),
        demo_explanation="Applying X only on wire q[0] flips the state from |00> to |10> (leftmost bit = 1).",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_qubits_1",
                prompt="Which condition must valid qubit amplitudes alpha and beta satisfy?",
                options=("alpha + beta = 1", "|alpha|^2 + |beta|^2 = 1", "alpha = beta", "|alpha| * |beta| = 1"),
                correct_index=1,
                explanation="Total measurement probability across basis outcomes must equal 1.",
            ),
            InternalQuizQuestion(
                question_id="q_qubits_2",
                prompt="In a 2-qubit register starting at |00>, what state does X(1) produce in Qora wire order?",
                options=("10", "01", "11", "00"),
                correct_index=1,
                explanation="q[0] remains 0 (left bit) and q[1] flips to 1 (right bit), giving '01'.",
            ),
        ),
        practice_task_id="task_bit_flip_x",
    ),
    InternalLessonSpec(
        lesson_id="lesson_superposition",
        concept_id="superposition",
        title="2. Quantum Superposition & the Hadamard Gate",
        difficulty_tier="beginner",
        estimated_minutes=10,
        learning_objectives=(
            "Create equal superpositions |+> and |-> using the Hadamard gate.",
            "Distinguish coherent quantum superposition from classical uncertainty.",
        ),
        concept_explanation=(
            "Superposition allows a qubit to hold a coherent linear combination of |0> and |1> simultaneously. "
            "Applying a Hadamard gate H transforms |0> into |+> = (|0> + |1>)/sqrt(2), and crucially H(|+>) interferes amplitudes back into deterministic |0>."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Hadamard Unitary",
                expression="H = (1/sqrt(2)) [[1, 1], [1, -1]]",
                interpretation="Maps computational basis states {|0>, |1>} to equal-amplitude X-basis states {|+>, |->}.",
            ),
            LessonFormula(
                title="Self-Inverse Superposition",
                expression="H|0> = (|0> + |1>)/sqrt(2) = |+>,   H|+> = |0>",
                interpretation="Demonstrates coherent interference that no classical 50/50 coin flip can replicate.",
            ),
        ),
        interactive_experiment_id="superposition",
        demo_circuit=_demo_circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], "lesson_superposition"),
        demo_explanation="H puts q[0] along the +X equator of the Bloch sphere, yielding 50% |0> and 50% |1>.",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_sup_1",
                prompt="What is the state after applying H twice to |0> (H -> H)?",
                options=("|+>", "|->", "|0>", "|1>"),
                correct_index=2,
                explanation="Since H^2 = I, constructive interference restores |0> with 100% certainty.",
            ),
        ),
        practice_task_id="task_hadamard_plus",
    ),
    InternalLessonSpec(
        lesson_id="lesson_quantum_measurement",
        concept_id="quantum_measurement",
        title="3. Born Rule, Measurement & State Collapse",
        difficulty_tier="beginner",
        estimated_minutes=10,
        learning_objectives=(
            "Compute Z-basis measurement probabilities via Born's rule.",
            "Understand projective collapse and finite-shot sampling variance.",
        ),
        concept_explanation=(
            "Observing a qubit in the computational basis projects |psi> = alpha|0> + beta|1> onto |0> with probability |alpha|^2 "
            "or |1> with probability |beta|^2. Each hardware shot samples independently, so finite shot histograms fluctuate around exact probabilities."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Born Probability Rule",
                expression="P(0) = |<0|psi>|^2 = |alpha|^2,   P(1) = |<1|psi>|^2 = |beta|^2",
                interpretation="Relative phases cancel in |alpha|^2 and |beta|^2 until converted by an interference gate.",
            ),
        ),
        interactive_experiment_id="measurement",
        demo_circuit=_demo_circuit(1, 1, [("ry", [0], [2.094395], 0)], [(0, 0)], "lesson_quantum_measurement"),
        demo_explanation="RY(2*pi/3) sets P(0)=0.25 and P(1)=0.75, illustrating biased Born probabilities.",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_meas_1",
                prompt="If |psi> = (1/2)|0> - (sqrt(3)/2)|1>, what is P(1) in the Z basis?",
                options=("0.25", "0.50", "0.75", "-0.75"),
                correct_index=2,
                explanation="Probabilities are squared magnitudes: | -sqrt(3)/2 |^2 = 3/4 = 0.75.",
            ),
        ),
        practice_task_id="task_measure_superposition_code",
    ),
    InternalLessonSpec(
        lesson_id="lesson_quantum_gates",
        concept_id="quantum_gates",
        title="4. Single-Qubit Rotations & Multi-Qubit Gates",
        difficulty_tier="intermediate",
        estimated_minutes=12,
        learning_objectives=(
            "Parameterize continuous Bloch-sphere rotations RX, RY, and RZ.",
            "Control target flips using CX (CNOT) and swap states with SWAP.",
        ),
        concept_explanation=(
            "Every single-qubit unitary acts as a rotation on the Bloch sphere, while entangling two-qubit gates like CX(control, target) "
            "apply X to the target wire conditionally when the control wire is |1>."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="RY Rotation Action",
                expression="RY(theta)|0> = cos(theta/2)|0> + sin(theta/2)|1>",
                interpretation="Continuously tunes Z-basis amplitudes along the real X-Z plane.",
            ),
            LessonFormula(
                title="Controlled-NOT Truth Map",
                expression="CX|c, t> = |c, c XOR t>",
                interpretation="Control wire c stays unchanged in the Z basis while target t flips iff c=1.",
            ),
        ),
        interactive_experiment_id="gate_transformations",
        demo_circuit=_demo_circuit(2, 2, [("x", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "lesson_quantum_gates"),
        demo_explanation="X(0) sets control q[0]=1 so CX(0,1) flips target q[1], yielding |11>.",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_gates_1",
                prompt="Starting from |10> (q0=1, q1=0), what state does CX(1, 0) produce?",
                options=("|11>", "|10>", "|01>", "|00>"),
                correct_index=1,
                explanation="Because q[1] is the control qubit and equals |0>, CX(1, 0) leaves q[0] unchanged at |10>.",
            ),
        ),
        practice_task_id="task_cnot_control_flip",
    ),
    InternalLessonSpec(
        lesson_id="lesson_quantum_circuits",
        concept_id="quantum_circuits",
        title="5. Gate Ordering, Non-Commutativity & Debugging",
        difficulty_tier="intermediate",
        estimated_minutes=12,
        learning_objectives=(
            "Trace multi-layer circuits left-to-right across qubit wires.",
            "Identify bugs caused by reversing non-commuting quantum gates.",
        ),
        concept_explanation=(
            "Matrix multiplication does not generally commute (AB != BA). Reordering two gates—such as placing CX before H instead of H before CX—"
            "completely changes whether qubits become entangled or remain in a separable state."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Circuit Composition Order",
                expression="U_total|psi_0> = U_k ... U_2 U_1 |psi_0>",
                interpretation="Layer 0 acts first on |0...0>, followed by layers 1, 2, ..., k.",
            ),
        ),
        interactive_experiment_id="gate_transformations",
        demo_circuit=_demo_circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "lesson_quantum_circuits"),
        demo_explanation="Contrast H(0) -> CX(0,1) (Bell state) against CX(0,1) -> H(0) (separable |+0>).",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_circ_1",
                prompt="Which gate pair commutes (AB = BA) on the same qubit?",
                options=("X and H", "Z and H", "X and X", "H and S"),
                correct_index=2,
                explanation="Any gate always commutes with itself (X*X = I); H, X, Z, and S generally do not commute with each other.",
            ),
        ),
        practice_task_id="task_debug_cnot_order",
    ),
    InternalLessonSpec(
        lesson_id="lesson_entanglement",
        concept_id="entanglement",
        title="6. Quantum Entanglement & Bell States",
        difficulty_tier="intermediate",
        estimated_minutes=14,
        learning_objectives=(
            "Prepare all four Bell basis states and verify non-separability.",
            "Interpret reduced density matrix purity (r = 0 on the Bloch sphere) for entangled subsystems.",
        ),
        concept_explanation=(
            "An entangled state cannot be factored as |a> ⊗ |b>. In |Phi+> = (|00> + |11>)/sqrt(2), measuring qubit 0 alone looks completely random "
            "(Bloch radius r = 0), yet qubit 1's measurement outcome is 100% correlated with qubit 0."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Bell State |Phi+>",
                expression="|Phi+> = CX(0,1)(H ⊗ I)|00> = (|00> + |11>)/sqrt(2)",
                interpretation="Tracing out either qubit yields rho_0 = I/2 with Bloch purity r = 0.",
            ),
        ),
        interactive_experiment_id="entanglement",
        demo_circuit=_demo_circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "lesson_entanglement"),
        demo_explanation="After CX(0,1), both Bloch vectors shrink to the center (r=0) indicating maximal entanglement.",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_ent_1",
                prompt="Why does an individual qubit in |Phi+> have Bloch vector length r = 0?",
                options=(
                    "The qubit decayed due to noise",
                    "Its information resides in joint two-qubit correlations, making the single-qubit reduced state maximally mixed",
                    "CX erased qubit 0",
                    "Measurement already occurred",
                ),
                correct_index=1,
                explanation="Maximal entanglement gives maximal local entropy (reduced density matrix I/2, purity r=0).",
            ),
        ),
        practice_task_id="task_bell_phi_plus",
    ),
    InternalLessonSpec(
        lesson_id="lesson_quantum_interference",
        concept_id="quantum_interference",
        title="7. Relative Phase & Quantum Interference",
        difficulty_tier="intermediate",
        estimated_minutes=14,
        learning_objectives=(
            "Distinguish unobservable global phase from interference-driving relative phase.",
            "Construct phase-kick and H-Z-H interference circuits.",
        ),
        concept_explanation=(
            "Quantum algorithms harness wave-like interference: amplitudes with equal sign add constructively while opposite signs cancel destructively. "
            "Applying Z inside a Hadamard sandwich (H-Z-H) flips |0> to |1> purely by inverting relative phase."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Hadamard Conjugation Identity",
                expression="H Z H = X,   H X H = Z",
                interpretation="Phase rotations in the X basis act as bit flips in the Z basis.",
            ),
        ),
        interactive_experiment_id="interference",
        demo_circuit=_demo_circuit(1, 1, [("h", [0], [], 0), ("z", [0], [], 1), ("h", [0], [], 2)], [(0, 0)], "lesson_quantum_interference"),
        demo_explanation="Watch q[0] move from |0> -> |+> -> |-> -> |1> via phase interference.",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_int_1",
                prompt="What is the state after H -> Z -> H starting from |0>?",
                options=("|0>", "|1>", "|+>", "|->"),
                correct_index=1,
                explanation="H|0>=|+>, Z|+>=|->, and H|->=|1>.",
            ),
        ),
        practice_task_id="task_z_phase_interference",
    ),
    InternalLessonSpec(
        lesson_id="lesson_quantum_algorithms",
        concept_id="quantum_algorithms",
        title="8. Quantum Algorithms: Deutsch-Jozsa, Grover & QFT",
        difficulty_tier="advanced",
        estimated_minutes=18,
        learning_objectives=(
            "Trace phase kickback in Deutsch-Jozsa and amplitude amplification in Grover's search.",
            "Explore QFT phase rotations and small-qubit demonstrations responsibly.",
        ),
        concept_explanation=(
            "Core quantum algorithms combine superposition, oracle phase kickback, entanglement, and interference to extract global properties "
            "or amplify marked solutions using fewer queries than classical brute force."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Phase Kickback",
                expression="CX(|+> ⊗ |->) = |-> ⊗ |->",
                interpretation="An oracle targeting an ancilla in |-> kicks a (-1)^f(x) phase back onto the input register.",
            ),
            LessonFormula(
                title="Grover Diffusion Operator",
                expression="D = H^(⊗ n)(2|0><0| - I)H^(⊗ n)",
                interpretation="Reflects amplitudes about the mean, boosting marked target probabilities.",
            ),
        ),
        interactive_experiment_id="grover",
        demo_circuit=_demo_circuit(
            2, 2, [("x", [1], [], 0), ("h", [0], [], 1), ("h", [1], [], 1), ("cx", [0, 1], [], 2), ("h", [0], [], 3)], [(0, 0), (1, 1)], "lesson_quantum_algorithms"
        ),
        demo_explanation="Deutsch's balanced oracle flips q[0] deterministically to |1> in a single oracle query.",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_alg_1",
                prompt="Why is the ancilla qubit initialized in |-> in Deutsch's algorithm?",
                options=(
                    "To reset the qubit to |0>",
                    "Because |-> is an eigenstate of X with eigenvalue -1, causing phase kickback onto the query qubit",
                    "To eliminate all superposition",
                    "To add depolarizing noise",
                ),
                correct_index=1,
                explanation="X|-> = -|-> converts oracle bit flips into relative phase shifts on the query register.",
            ),
        ),
        practice_task_id="task_deutsch_balanced_oracle",
    ),
    InternalLessonSpec(
        lesson_id="lesson_circuit_optimization",
        concept_id="circuit_optimization",
        title="9. Circuit Depth, CNOT Optimization & Decoherence",
        difficulty_tier="advanced",
        estimated_minutes=15,
        learning_objectives=(
            "Cancel self-inverse gates and reduce two-qubit CNOT count and circuit depth.",
            "Connect circuit depth to depolarizing noise sensitivity and Hellinger fidelity.",
        ),
        concept_explanation=(
            "On noisy quantum processors, every additional layer and two-qubit gate lowers state fidelity. "
            "Using algebraic identities (H^2 = I, X^2 = I, Z^2 = I) preserves exact ideal behavior while dramatically improving noisy fidelity."
        ),
        mathematical_formulas=(
            LessonFormula(
                title="Self-Inverse Clifford Identities",
                expression="H^2 = X^2 = Y^2 = Z^2 = CX^2 = I",
                interpretation="Adjacent inverse pairs collapse directly without altering the unitary.",
            ),
        ),
        interactive_experiment_id="decoherence",
        demo_circuit=_demo_circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "lesson_circuit_optimization"),
        demo_explanation="Minimal 2-gate Bell circuit achieves higher Hellinger fidelity under noise than unsimplified versions.",
        quiz_questions=(
            InternalQuizQuestion(
                question_id="q_opt_1",
                prompt="Why does reducing CNOT count matter more than removing single-qubit Z gates on NISQ hardware?",
                options=(
                    "Two-qubit entangling gates typically exhibit higher error rates and longer durations",
                    "Single-qubit gates cannot cause decoherence",
                    "CNOT gates always produce |00>",
                    "Z gates are forbidden in OpenQASM",
                ),
                correct_index=0,
                explanation="Minimizing noisy two-qubit gates and critical-path depth preserves Hellinger fidelity.",
            ),
        ),
        practice_task_id="task_optimize_redundant_bell",
    ),
)

LESSONS_BY_ID: dict[str, InternalLessonSpec] = {lesson.lesson_id: lesson for lesson in LESSONS}
LESSONS_BY_CONCEPT: dict[str, InternalLessonSpec] = {lesson.concept_id: lesson for lesson in LESSONS}
