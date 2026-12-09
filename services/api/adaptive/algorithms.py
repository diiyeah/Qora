"""Searchable Quantum Algorithm Library covering 8 foundational & variational algorithms (Feature Group F)."""

import math
from typing import Any

from packages.schema.adaptive import (
    AlgorithmDemoSpec,
    AlgorithmSimulateRequest,
    AlgorithmSimulationResponse,
)
from packages.schema.models import Circuit, Gate
from services.api.convert.qiskit import schema_to_code
from services.api.errors import PlatformError
from services.api.simulate.runner import simulate_arbitrary_circuit
from services.api.tutor.explainer import build_step_explanations


def _alg_circuit(
    num_qubits: int,
    num_clbits: int,
    gates: list[tuple[str, list[int], list[float], int]],
    measurements: list[tuple[int, int]],
    alg_id: str,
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
            "metadata": {"framework": "qiskit", "task_id": alg_id},
        }
    )


def _controlled_phase_gates(
    control: int,
    target: int,
    theta: float,
    start_layer: int,
) -> list[tuple[str, list[int], list[float], int]]:
    """Decompose CP(theta) into supported Contract gates: P(theta/2), CX, P(-theta/2), CX."""
    half = theta / 2.0
    return [
        ("p", [control], [half], start_layer),
        ("p", [target], [half], start_layer),
        ("cx", [control, target], [], start_layer + 1),
        ("p", [target], [-half], start_layer + 2),
        ("cx", [control, target], [], start_layer + 3),
    ]


def _build_qft_3_circuit() -> Circuit:
    # Prepare sample input state |101> (q0=1, q2=1) then apply 3-qubit QFT
    gates: list[tuple[str, list[int], list[float], int]] = [
        ("x", [0], [], 0),
        ("x", [2], [], 0),
        ("h", [0], [], 1),
    ]
    gates.extend(_controlled_phase_gates(1, 0, math.pi / 2.0, 2))
    gates.extend(_controlled_phase_gates(2, 0, math.pi / 4.0, 6))
    gates.append(("h", [1], [], 10))
    gates.extend(_controlled_phase_gates(2, 1, math.pi / 2.0, 11))
    gates.append(("h", [2], [], 15))
    gates.append(("swap", [0, 2], [], 16))
    return _alg_circuit(3, 3, gates, [(0, 0), (1, 1), (2, 2)], "qft")


def _build_shor_toy_circuit() -> Circuit:
    # Educational 4-qubit period-finding demonstration (period r=2 interference structure for N=15, a=11)
    # Counting register q[0..1], work register q[2..3] initialized to |1>
    gates: list[tuple[str, list[int], list[float], int]] = [
        ("x", [3], [], 0),
        ("h", [0], [], 1),
        ("h", [1], [], 1),
        # Modular multiplication U_a^(2^k) toy period-2 oracle on work bit q[2]
        ("cx", [1, 2], [], 2),
        # Inverse QFT on 2-qubit counting register q[0..1]
        ("swap", [0, 1], [], 3),
        ("h", [0], [], 4),
    ]
    gates.extend(_controlled_phase_gates(0, 1, -math.pi / 2.0, 5))
    gates.append(("h", [1], [], 9))
    return _alg_circuit(4, 4, gates, [(0, 0), (1, 1), (2, 2), (3, 3)], "shor_demo")


def _build_algorithms() -> tuple[AlgorithmDemoSpec, ...]:
    bell_c = _alg_circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "bell_state")
    teleport_c = _alg_circuit(
        3,
        3,
        [
            # Prepare message qubit q[0] in state RY(pi/3)|0>
            ("ry", [0], [math.pi / 3.0], 0),
            # Create Bell channel across q[1] (Alice) and q[2] (Bob)
            ("h", [1], [], 0),
            ("cx", [1, 2], [], 1),
            # Alice Bell-basis interaction & deferred coherent classical correction onto Bob's q[2]
            ("cx", [0, 1], [], 2),
            ("h", [0], [], 3),
            ("cx", [1, 2], [], 4),
            ("cz", [0, 2], [], 5),
        ],
        [(0, 0), (1, 1), (2, 2)],
        "quantum_teleportation",
    )
    dj_c = _alg_circuit(
        3,
        3,
        [
            ("x", [2], [], 0),
            ("h", [0], [], 1),
            ("h", [1], [], 1),
            ("h", [2], [], 1),
            ("cx", [0, 2], [], 2),
            ("cx", [1, 2], [], 3),
            ("h", [0], [], 4),
            ("h", [1], [], 4),
        ],
        [(0, 0), (1, 1), (2, 2)],
        "deutsch_jozsa",
    )
    grover_c = _alg_circuit(
        2,
        2,
        [
            ("h", [0], [], 0),
            ("h", [1], [], 0),
            # Oracle marking |11>
            ("cz", [0, 1], [], 1),
            # Diffusion operator H-X-CZ-X-H
            ("h", [0], [], 2),
            ("h", [1], [], 2),
            ("x", [0], [], 3),
            ("x", [1], [], 3),
            ("cz", [0, 1], [], 4),
            ("x", [0], [], 5),
            ("x", [1], [], 5),
            ("h", [0], [], 6),
            ("h", [1], [], 6),
        ],
        [(0, 0), (1, 1)],
        "grover_search",
    )
    qft_c = _build_qft_3_circuit()
    shor_c = _build_shor_toy_circuit()
    vqe_c = _alg_circuit(
        2,
        2,
        [
            ("ry", [0], [1.1], 0),
            ("ry", [1], [2.04], 0),
            ("cx", [0, 1], [], 1),
        ],
        [(0, 0), (1, 1)],
        "vqe_demo",
    )
    qaoa_c = _alg_circuit(
        2,
        2,
        [
            ("h", [0], [], 0),
            ("h", [1], [], 0),
            # Cost unitary exp(-i * gamma * Z0 Z1)
            ("cx", [0, 1], [], 1),
            ("rz", [1], [1.570796], 2),
            ("cx", [0, 1], [], 3),
            # Mixer unitary exp(-i * beta * (X0 + X1))
            ("rx", [0], [0.785398], 4),
            ("rx", [1], [0.785398], 4),
        ],
        [(0, 0), (1, 1)],
        "qaoa_demo",
    )

    specs = (
        AlgorithmDemoSpec(
            algorithm_id="bell_state",
            name="Bell-State Preparation",
            category="entanglement",
            difficulty_tier="beginner",
            num_qubits=2,
            description="Prepares the maximally entangled two-qubit Bell state |Phi+> = (|00> + |11>)/sqrt(2).",
            purpose="Demonstrate non-separable quantum correlations and maximal local entanglement.",
            mathematical_background="|Phi+> = CX(0,1)(H ⊗ I)|00> = (|00> + |11>)/sqrt(2). Reduced density purity is r=0.",
            circuit=bell_c,
            source_code=schema_to_code(bell_c),
            expected_output="50% |00>, 50% |11>, zero probability on |01> or |10>.",
            exercise_task_ids=["task_bell_phi_plus", "task_bell_psi_minus"],
        ),
        AlgorithmDemoSpec(
            algorithm_id="quantum_teleportation",
            name="Quantum Teleportation (Deferred-Measurement Form)",
            category="entanglement",
            difficulty_tier="intermediate",
            num_qubits=3,
            description="Transmits an arbitrary single-qubit state RY(pi/3)|0> from q[0] to Bob's wire q[2] using an entangled Bell pair.",
            purpose="Show how entanglement plus Bell-basis operations transfer an unknown quantum state without cloning.",
            mathematical_background="Uses |Phi+>_{1,2} and Bell measurement interactions CX(0,1), H(0) with coherent conditional corrections CX(1,2) and CZ(0,2) so q[2] recovers RY(pi/3)|0>.",
            hardware_scope_note="Implemented using deferred coherent measurement corrections (CX(1,2), CZ(0,2)) compatible with unitary pre-measurement simulation.",
            circuit=teleport_c,
            source_code=schema_to_code(teleport_c),
            expected_output="Bob's qubit q[2] reproduces P(0)=0.75, P(1)=0.25 matching RY(pi/3)|0>.",
            parameter_names=["message_theta"],
            default_params=[round(math.pi / 3.0, 4)],
            exercise_task_ids=["task_bell_phi_plus"],
        ),
        AlgorithmDemoSpec(
            algorithm_id="deutsch_jozsa",
            name="Deutsch-Jozsa Algorithm (2-Bit Balanced Oracle)",
            category="algorithms",
            difficulty_tier="intermediate",
            num_qubits=3,
            description="Determines whether a binary function f(x0, x1) is constant or balanced in a single oracle call.",
            purpose="Demonstrate exponential query-complexity separation over deterministic classical queries via phase kickback.",
            mathematical_background="Ancilla q[2] in |-> reflects (-1)^(x0 XOR x1) back onto query wires q[0], q[1]; final Hadamards read |11> instead of |00>.",
            circuit=dj_c,
            source_code=schema_to_code(dj_c),
            expected_output="Query wires q[0..1] measure '11' (non-zero string) with 100% certainty, proving f is balanced.",
            exercise_task_ids=["task_deutsch_balanced_oracle"],
        ),
        AlgorithmDemoSpec(
            algorithm_id="grover_search",
            name="Grover's Amplitude Amplification (2-Qubit Search)",
            category="algorithms",
            difficulty_tier="intermediate",
            num_qubits=2,
            description="Marks target state |11> with a phase oracle CZ(0,1) and amplifies its amplitude to 100% in 1 Grover iteration.",
            purpose="Illustrate quadratic O(sqrt(N)) unstructured search speedup via amplitude reflection about the mean.",
            mathematical_background="G = H^(⊗ 2) X^(⊗ 2) CZ X^(⊗ 2) H^(⊗ 2) * CZ rotates the uniform state |++> directly onto |11> for N=4.",
            circuit=grover_c,
            source_code=schema_to_code(grover_c),
            expected_output="100% probability on marked target state |11> after 1 iteration.",
            exercise_task_ids=["task_z_phase_interference"],
        ),
        AlgorithmDemoSpec(
            algorithm_id="qft",
            name="Quantum Fourier Transform (3-Qubit)",
            category="algorithms",
            difficulty_tier="advanced",
            num_qubits=3,
            description="Transforms computational basis state |101> into equal-magnitude Fourier basis phases across all 8 states.",
            purpose="Serve as the core frequency-domain subroutine behind phase estimation and period finding.",
            mathematical_background="QFT|x> = (1/sqrt(N)) sum_{k=0}^{N-1} e^(2*pi*i*x*k/N)|k> implemented with Hadamards, decomposed CP(pi/2^m) gates, and SWAP reversal.",
            circuit=qft_c,
            source_code=schema_to_code(qft_c),
            expected_output="Uniform 12.5% probability across all 8 basis states with distinct Fourier relative phases.",
            exercise_task_ids=["task_relative_phase_quiz"],
        ),
        AlgorithmDemoSpec(
            algorithm_id="shor_demo",
            name="Shor's Period-Finding Educational Demo (N=15 Toy)",
            category="algorithms",
            difficulty_tier="advanced",
            num_qubits=4,
            description="Small 4-qubit demonstration illustrating quantum period-finding structure (superposition -> modular oracle -> inverse QFT).",
            purpose="Teach how inverse QFT extracts modular period peaks from periodic modular exponentiation states.",
            mathematical_background="Counting qubits q[0..1] accumulate period r=2 peaks from modular oracle entanglement with work register q[2..3], revealing |00> and |10>.",
            hardware_scope_note=(
                "Educational 4-qubit demonstration only: factoring cryptographically relevant RSA integers requires thousands of "
                "logical fault-tolerant qubits and scalable modular arithmetic circuits."
            ),
            circuit=shor_c,
            source_code=schema_to_code(shor_c),
            expected_output="Counting register peaks on period-2 multiples ('00' and '10') in the upper two wires.",
            exercise_task_ids=["task_deutsch_balanced_oracle"],
        ),
        AlgorithmDemoSpec(
            algorithm_id="vqe_demo",
            name="Variational Quantum Eigensolver (2-Qubit Toy Hamiltonian)",
            category="variational",
            difficulty_tier="advanced",
            num_qubits=2,
            description="Evaluates a parameterized 2-qubit hardware-efficient ansatz RY(theta0)-RY(theta1)-CX against H = Z0*Z1 + 0.5*X0.",
            purpose="Demonstrate hybrid quantum-classical expectation estimation for near-term NISQ chemistry/physics problems.",
            mathematical_background="Measures E(theta0, theta1) = <psi(theta)| (Z0 Z1 + 0.5 X0) |psi(theta)> directly from the simulated quantum state.",
            hardware_scope_note="Small 2-qubit educational Hamiltonian example; realistic molecular VQE requires many qubits, Pauli-term grouping, and classical optimizer loops.",
            circuit=vqe_c,
            source_code=schema_to_code(vqe_c),
            expected_output="Expectation energy <H> computed directly from ansatz state probabilities and amplitudes.",
            parameter_names=["theta_0", "theta_1"],
            default_params=[1.1, 2.04],
            exercise_task_ids=["task_ry_biased_superposition"],
        ),
        AlgorithmDemoSpec(
            algorithm_id="qaoa_demo",
            name="QAOA MaxCut Demonstration (2-Node Graph)",
            category="variational",
            difficulty_tier="advanced",
            num_qubits=2,
            description="Applies cost separator RZZ(2*gamma) and mixer RX(2*beta) layers to find cut states |01> and |10>.",
            purpose="Show how alternating cost and mixer Hamiltonians bias probability mass toward combinatorial optima.",
            mathematical_background="U(gamma, beta) = exp(-i*beta*(X0+X1)) exp(-i*gamma*Z0 Z1) |++> amplifies anti-aligned cut configurations |01> and |10>.",
            hardware_scope_note="2-node graph demonstration; large combinatorial MaxCut graphs require deeper p-layer schedules and classical parameter tuning.",
            circuit=qaoa_c,
            source_code=schema_to_code(qaoa_c),
            expected_output="High probability on optimal MaxCut assignments |01> and |10>.",
            parameter_names=["gamma", "beta"],
            default_params=[0.7854, 0.3927],
            exercise_task_ids=["task_optimize_cnot_depth_quiz"],
        ),
    )
    return specs


ALGORITHMS: tuple[AlgorithmDemoSpec, ...] = _build_algorithms()
ALGORITHMS_BY_ID: dict[str, AlgorithmDemoSpec] = {a.algorithm_id: a for a in ALGORITHMS}


def list_algorithms(query: str | None = None, difficulty_tier: str | None = None) -> list[AlgorithmDemoSpec]:
    items = list(ALGORITHMS)
    if difficulty_tier:
        items = [a for a in items if a.difficulty_tier == difficulty_tier]
    if query and query.strip():
        q = query.strip().lower()
        items = [
            a
            for a in items
            if q in a.name.lower()
            or q in a.description.lower()
            or q in a.category.lower()
            or q in a.purpose.lower()
        ]
    return items


def _apply_algorithm_params(alg: AlgorithmDemoSpec, params: list[float]) -> Circuit:
    if not params:
        return alg.circuit
    if alg.algorithm_id == "quantum_teleportation":
        theta = params[0]
        new_gates = [
            Gate(
                name=g.name,
                qubits=list(g.qubits),
                params=[theta] if idx == 0 and g.name == "ry" else list(g.params),
                layer=g.layer,
            )
            for idx, g in enumerate(alg.circuit.gates)
        ]
        return alg.circuit.model_copy(update={"gates": new_gates})
    if alg.algorithm_id == "vqe_demo" and len(params) >= 2:
        new_gates = [
            Gate(
                name=g.name,
                qubits=list(g.qubits),
                params=[params[0]] if idx == 0 else ([params[1]] if idx == 1 else list(g.params)),
                layer=g.layer,
            )
            for idx, g in enumerate(alg.circuit.gates)
        ]
        return alg.circuit.model_copy(update={"gates": new_gates})
    if alg.algorithm_id == "qaoa_demo" and len(params) >= 2:
        gamma, beta = params[0], params[1]
        new_gates = []
        for g in alg.circuit.gates:
            if g.name == "rz":
                new_gates.append(Gate(name="rz", qubits=list(g.qubits), params=[2.0 * gamma], layer=g.layer))
            elif g.name == "rx":
                new_gates.append(Gate(name="rx", qubits=list(g.qubits), params=[2.0 * beta], layer=g.layer))
            else:
                new_gates.append(g)
        return alg.circuit.model_copy(update={"gates": new_gates})
    return alg.circuit


def _compute_vqe_energy(ideal_probs: dict[str, float], sv_pairs: list[list[float]]) -> float:
    # H = Z0*Z1 + 0.5*X0
    zz_exp = (
        ideal_probs.get("00", 0.0)
        + ideal_probs.get("11", 0.0)
        - ideal_probs.get("01", 0.0)
        - ideal_probs.get("10", 0.0)
    )
    # <X0> = 2 * Re(conj(a00)*a10 + conj(a01)*a11) where order is wire [00, 01, 10, 11]
    a00 = complex(sv_pairs[0][0], sv_pairs[0][1])
    a01 = complex(sv_pairs[1][0], sv_pairs[1][1])
    a10 = complex(sv_pairs[2][0], sv_pairs[2][1])
    a11 = complex(sv_pairs[3][0], sv_pairs[3][1])
    x0_exp = 2.0 * ((a00.conjugate() * a10).real + (a01.conjugate() * a11).real)
    return round(zz_exp + 0.5 * x0_exp, 4)


def run_algorithm_demo(
    algorithm_id: str,
    request: AlgorithmSimulateRequest,
) -> AlgorithmSimulationResponse:
    alg = ALGORITHMS_BY_ID.get(algorithm_id)
    if alg is None:
        raise PlatformError("not_found", f"Algorithm '{algorithm_id}' not found.", status_code=404)

    circuit = _apply_algorithm_params(alg, request.params)
    noise = {"type": "depolarizing", "rate": request.noise_rate} if request.noise_rate > 0.0 else None
    sim = simulate_arbitrary_circuit(
        circuit,
        backend="aer",
        shots=request.shots,
        noise=noise,
        seed=request.seed,
        include_per_gate_states=True,
    )
    if alg.algorithm_id == "vqe_demo":
        sim["vqe_expectation_energy"] = _compute_vqe_energy(sim["ideal_probabilities"], sim["statevector"])
    if alg.algorithm_id == "qaoa_demo":
        cut_prob = sim["ideal_probabilities"].get("01", 0.0) + sim["ideal_probabilities"].get("10", 0.0)
        sim["qaoa_cut_probability"] = round(cut_prob, 4)

    step_explanations, _, _ = build_step_explanations(circuit)
    updated_alg = alg.model_copy(update={"circuit": circuit, "source_code": schema_to_code(circuit)})
    return AlgorithmSimulationResponse(
        algorithm=updated_alg,
        simulation=sim,
        step_explanations=step_explanations,
    )
