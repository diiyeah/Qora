"""Real multi-backend arbitrary circuit simulation, step-by-step Bloch vectors, and noise analysis."""

from importlib.metadata import version
import math
from typing import Any

import numpy as np
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector, partial_trace
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, depolarizing_error

from packages.schema.models import Circuit, Gate
from services.api.analyze.metrics import analyze_circuit
from services.api.analyze.noise import evaluate_noise_sensitivity
from services.api.convert.qiskit import schema_to_qiskit
from services.api.errors import PlatformError
from services.api.simulate.base import BackendAdapter
from services.api.simulate.cirq_adapter import CirqAdapter
from services.api.simulate.pennylane import PennyLaneAdapter
from services.api.simulate.qbraid_adapter import qBraidAdapter
from services.api.simulate.qbraid_cloud import QBraidCloudAdapter


class _AerFallbackAdapter(BackendAdapter):
    @property
    def name(self) -> str:
        return "aer"

    def capabilities(self) -> dict[str, Any]:
        return {"max_qubits": 30, "supports_statevector": True, "supports_noise": True}

    def run(
        self,
        circuit: Circuit,
        shots: int = 1024,
        noise: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        wire_counts = _run_aer_counts(circuit, shots=shots, seed=seed, noise=noise)
        return {
            "counts": {b[::-1]: c for b, c in wire_counts.items()},
            "backend": {
                "name": "aer",
                "version": version("qiskit-aer"),
                "framework": "qiskit",
                "framework_version": version("qiskit"),
            },
        }


def _statevector_to_bloch_vectors(sv: Statevector, num_qubits: int) -> list[dict[str, float]]:
    """Compute exact reduced single-qubit Bloch coordinates (theta, phi, r) for each wire."""
    vectors: list[dict[str, float]] = []
    pauli_x = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.complex128)
    pauli_y = np.array([[0.0, -1.0j], [1.0j, 0.0]], dtype=np.complex128)
    pauli_z = np.array([[1.0, 0.0], [0.0, -1.0]], dtype=np.complex128)

    for q in range(num_qubits):
        trace_out = [i for i in range(num_qubits) if i != q]
        if trace_out:
            rho = partial_trace(sv, trace_out)
            mat = np.asarray(rho.data, dtype=np.complex128)
        else:
            vec = np.asarray(sv.data, dtype=np.complex128)
            mat = np.outer(vec, np.conjugate(vec))

        bx = float(np.real(np.trace(mat @ pauli_x)))
        by = float(np.real(np.trace(mat @ pauli_y)))
        bz = float(np.real(np.trace(mat @ pauli_z)))
        r = float(min(1.0, max(0.0, math.sqrt(bx * bx + by * by + bz * bz))))
        if r < 1e-6:
            theta = 0.0
            phi = 0.0
        else:
            cos_theta = min(1.0, max(-1.0, bz / r))
            theta = float(math.acos(cos_theta))
            phi = float(math.atan2(by, bx))
            if phi < 0.0:
                phi += 2.0 * math.pi
        vectors.append(
            {
                "theta": round(theta, 6),
                "phi": round(phi, 6),
                "r": round(r, 6),
                "x": round(bx, 6),
                "y": round(by, 6),
                "z": round(bz, 6),
            }
        )
    return vectors


def _sv_to_pairs(sv: Statevector) -> list[list[float]]:
    data = np.asarray(sv.data, dtype=np.complex128)
    # Reorder basis states to Qora wire convention (q0 on left)
    n = int(round(math.log2(len(data)))) if len(data) > 0 else 0
    ordered: list[list[float]] = []
    for wire_idx in range(len(data)):
        wire_bits = format(wire_idx, f"0{n}b") if n > 0 else ""
        qiskit_idx = int(wire_bits[::-1], 2) if wire_bits else 0
        amp = data[qiskit_idx]
        ordered.append([round(float(amp.real), 6), round(float(amp.imag), 6)])
    return ordered


def _sv_to_wire_probs(sv: Statevector, num_qubits: int) -> dict[str, float]:
    probs = np.asarray(sv.probabilities(), dtype=np.float64)
    out: dict[str, float] = {}
    for qiskit_idx, prob in enumerate(probs):
        p = float(prob)
        if p > 1e-12:
            wire_bits = format(qiskit_idx, f"0{num_qubits}b")[::-1]
            out[wire_bits] = round(p, 6)
    return out


def compute_per_gate_evolution(circuit: Circuit) -> tuple[list[list[dict[str, float]]], list[dict[str, Any]], Statevector]:
    """Compute exact per-gate Bloch states and step-by-step statevector snapshots."""
    sorted_gates = sorted(enumerate(circuit.gates), key=lambda pair: (pair[1].layer, pair[0]))
    per_gate_bloch: list[list[dict[str, float]]] = []
    step_traces: list[dict[str, Any]] = []

    qc = QuantumCircuit(circuit.num_qubits)
    sv = Statevector.from_instruction(qc)
    bloch0 = _statevector_to_bloch_vectors(sv, circuit.num_qubits)
    per_gate_bloch.append(bloch0)
    step_traces.append(
        {
            "step": 0,
            "gate": "init",
            "qubits": [],
            "params": [],
            "probabilities": _sv_to_wire_probs(sv, circuit.num_qubits),
            "statevector": _sv_to_pairs(sv),
            "bloch_vectors": bloch0,
        }
    )

    for step_idx, (_, gate) in enumerate(sorted_gates, start=1):
        single_gate_circuit = Circuit(
            num_qubits=circuit.num_qubits,
            num_clbits=0,
            gates=[
                Gate(
                    name=gate.name,
                    qubits=list(gate.qubits),
                    params=list(gate.params),
                    layer=0,
                )
            ],
            measurements=[],
            metadata=circuit.metadata,
        )
        step_qc = schema_to_qiskit(single_gate_circuit)
        sv = sv.evolve(step_qc)
        bloch = _statevector_to_bloch_vectors(sv, circuit.num_qubits)
        per_gate_bloch.append(bloch)
        step_traces.append(
            {
                "step": step_idx,
                "gate": gate.name,
                "qubits": list(gate.qubits),
                "params": list(gate.params),
                "probabilities": _sv_to_wire_probs(sv, circuit.num_qubits),
                "statevector": _sv_to_pairs(sv),
                "bloch_vectors": bloch,
            }
        )

    return per_gate_bloch, step_traces, sv


def _build_noise_model(noise: dict[str, Any]) -> NoiseModel:
    rate = float(noise.get("rate", noise.get("depolarizing_1q", 0.01)))
    rate = min(0.5, max(0.0, rate))
    noise_model = NoiseModel()
    err_1q = depolarizing_error(rate, 1)
    err_2q = depolarizing_error(min(0.75, rate * 2.0), 2)
    err_3q = depolarizing_error(min(0.75, rate * 3.0), 3)
    noise_model.add_all_qubit_quantum_error(err_1q, ["h", "x", "y", "z", "s", "sdg", "t", "tdg", "rx", "ry", "rz", "p"])
    noise_model.add_all_qubit_quantum_error(err_2q, ["cx", "cz", "swap"])
    noise_model.add_all_qubit_quantum_error(err_3q, ["ccx"])
    return noise_model


def _run_aer_counts(
    circuit: Circuit,
    *,
    shots: int,
    seed: int | None,
    noise: dict[str, Any] | None = None,
) -> dict[str, int]:
    measured = circuit
    if not circuit.measurements:
        measured = Circuit(
            num_qubits=circuit.num_qubits,
            num_clbits=circuit.num_qubits,
            gates=circuit.gates,
            measurements=[],
            metadata=circuit.metadata,
        )
        qc = schema_to_qiskit(measured)
        qc.measure(list(range(circuit.num_qubits)), list(range(circuit.num_qubits)))
    else:
        qc = schema_to_qiskit(measured)

    noise_model = _build_noise_model(noise) if noise else None
    simulator = AerSimulator(max_parallel_threads=1, noise_model=noise_model)
    result = simulator.run(qc, shots=shots, seed_simulator=seed).result()
    if not result.success:
        raise PlatformError("backend_unavailable", "AerSimulator could not complete the circuit.", status_code=503)
    raw = result.get_counts()
    return {str(bits).replace(" ", "")[::-1]: int(cnt) for bits, cnt in raw.items()}


def simulate_arbitrary_circuit(
    circuit: Circuit,
    *,
    backend: str = "aer",
    shots: int = 1024,
    noise: dict[str, Any] | None = None,
    seed: int | None = None,
    include_per_gate_states: bool = True,
    confirm_cloud_submission: bool = False,
) -> dict[str, Any]:
    """Simulate any validated Circuit on Aer (or Cirq/PennyLane/qBraid), returning counts, probabilities, statevector, and Bloch evolution."""
    normalized_backend = "aer" if backend in {"aer", "aer_simulator"} else backend
    if normalized_backend == "qbraid_cloud" and not confirm_cloud_submission:
        raise PlatformError(
            "backend_unavailable",
            "Confirm the qBraid cloud submission explicitly in the simulation request.",
            status_code=422,
        )

    per_gate_states: list[list[dict[str, float]]] = []
    step_traces: list[dict[str, Any]] = []
    if normalized_backend == "qbraid_cloud":
        # Do not build a dense local statevector for a remote hardware job.
        statevector_pairs: list[list[float]] = []
        ideal_probs: dict[str, float] = {}
    else:
        if include_per_gate_states:
            per_gate_states, step_traces, final_sv = compute_per_gate_evolution(circuit)
        else:
            unmeasured = Circuit(
                num_qubits=circuit.num_qubits,
                num_clbits=0,
                gates=circuit.gates,
                measurements=[],
                metadata=circuit.metadata,
            )
            final_sv = Statevector.from_instruction(schema_to_qiskit(unmeasured))

        statevector_pairs = _sv_to_pairs(final_sv)
        ideal_probs = _sv_to_wire_probs(final_sv, circuit.num_qubits)

    backend_info: dict[str, Any]
    if normalized_backend == "aer":
        counts = _run_aer_counts(circuit, shots=shots, seed=seed, noise=noise)
        backend_info = {
            "name": "aer",
            "version": version("qiskit-aer"),
            "framework": "qiskit",
            "framework_version": version("qiskit"),
            "shots": shots,
            "seed": seed,
            "noise_active": bool(noise),
        }
    elif normalized_backend == "cirq_simulator":
        adapter_res = CirqAdapter().run(circuit, shots=shots, noise=noise, seed=seed)
        # CirqAdapter normalizes to Qiskit order (q0 right); reverse for Qora wire order
        counts = {bits[::-1]: int(c) for bits, c in adapter_res["counts"].items()}
        backend_info = {**adapter_res["backend"], "shots": shots, "seed": seed, "noise_active": bool(noise)}
    elif normalized_backend == "pennylane_default.qubit":
        adapter_res = PennyLaneAdapter().run(circuit, shots=shots, noise=noise, seed=seed)
        counts = {bits[::-1]: int(c) for bits, c in adapter_res["counts"].items()}
        backend_info = {**adapter_res["backend"], "shots": shots, "seed": seed, "noise_active": False}
    elif normalized_backend == "qbraid_local":
        adapter = qBraidAdapter(fallback_adapter=_AerFallbackAdapter())
        adapter_res = adapter.run(circuit, shots=shots, noise=noise, seed=seed)
        counts = {bits[::-1]: int(c) for bits, c in adapter_res["counts"].items()}
        backend_info = {**adapter_res["backend"], "shots": shots, "seed": seed, "noise_active": bool(noise)}
    elif normalized_backend == "qbraid_cloud":
        adapter_res = QBraidCloudAdapter().run(circuit, shots=shots, noise=noise, seed=seed)
        counts = {bits[::-1]: int(c) for bits, c in adapter_res["counts"].items()}
        backend_info = {
            **adapter_res["backend"],
            "ideal_probabilities_source": "not_computed_for_remote_execution",
            "statevector_source": "not_available_for_remote_execution",
        }
    else:
        raise PlatformError("backend_unavailable", f"Unsupported backend '{backend}'.", status_code=422)

    total_counts = max(1, sum(counts.values()))
    probabilities = {bits: round(cnt / total_counts, 6) for bits, cnt in counts.items()}

    noise_analysis: dict[str, Any] | None = None
    if noise and normalized_backend == "aer":
        ideal_counts = _run_aer_counts(circuit, shots=shots, seed=seed, noise=None)
        noise_analysis = evaluate_noise_sensitivity(ideal_counts, counts, shots)

    metrics = analyze_circuit(circuit)["metrics"]
    return {
        "counts": counts,
        "probabilities": probabilities,
        "ideal_probabilities": ideal_probs,
        "statevector": statevector_pairs,
        "per_gate_states": per_gate_states,
        "step_traces": step_traces,
        "metrics": metrics,
        "noise_analysis": noise_analysis,
        "backend_info": backend_info,
    }
