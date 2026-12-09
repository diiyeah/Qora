"""Cirq simulator backend adapter covering all 16 QORA Circuit contract gates."""

from importlib.metadata import version
import math
from typing import Any

try:
    import cirq
except ImportError:
    cirq = None  # type: ignore[assignment]

from packages.schema.models import Circuit, Gate
from services.api.errors import PlatformError
from services.api.simulate.base import BackendAdapter

CIRQ_SUPPORTED_GATES: tuple[str, ...] = (
    "h",
    "x",
    "y",
    "z",
    "s",
    "sdg",
    "t",
    "tdg",
    "rx",
    "ry",
    "rz",
    "p",
    "cx",
    "cz",
    "swap",
    "ccx",
)


def build_cirq_circuit(circuit: Circuit, cirq_mod: Any) -> Any:
    """Translate a validated QORA Circuit schema into a Cirq Circuit preserving layer order."""
    qubits = [cirq_mod.LineQubit(i) for i in range(circuit.num_qubits)]
    c_circuit = cirq_mod.Circuit()

    ordered_gates: list[Gate] = [
        g for _, g in sorted(enumerate(circuit.gates), key=lambda pair: (pair[1].layer, pair[0]))
    ]
    for gate in ordered_gates:
        name = gate.name.lower()
        q_idx = gate.qubits
        params = gate.params or []

        if name == "h":
            c_circuit.append(cirq_mod.H(qubits[q_idx[0]]))
        elif name == "x":
            c_circuit.append(cirq_mod.X(qubits[q_idx[0]]))
        elif name == "y":
            c_circuit.append(cirq_mod.Y(qubits[q_idx[0]]))
        elif name == "z":
            c_circuit.append(cirq_mod.Z(qubits[q_idx[0]]))
        elif name == "s":
            c_circuit.append(cirq_mod.S(qubits[q_idx[0]]))
        elif name == "sdg":
            c_circuit.append((cirq_mod.S**-1)(qubits[q_idx[0]]))
        elif name == "t":
            c_circuit.append(cirq_mod.T(qubits[q_idx[0]]))
        elif name == "tdg":
            c_circuit.append((cirq_mod.T**-1)(qubits[q_idx[0]]))
        elif name == "rx":
            c_circuit.append(cirq_mod.rx(params[0])(qubits[q_idx[0]]))
        elif name == "ry":
            c_circuit.append(cirq_mod.ry(params[0])(qubits[q_idx[0]]))
        elif name == "rz":
            c_circuit.append(cirq_mod.rz(params[0])(qubits[q_idx[0]]))
        elif name == "p":
            c_circuit.append(cirq_mod.ZPowGate(exponent=params[0] / math.pi)(qubits[q_idx[0]]))
        elif name in {"cx", "cnot"}:
            c_circuit.append(cirq_mod.CNOT(qubits[q_idx[0]], qubits[q_idx[1]]))
        elif name == "cz":
            c_circuit.append(cirq_mod.CZ(qubits[q_idx[0]], qubits[q_idx[1]]))
        elif name == "swap":
            c_circuit.append(cirq_mod.SWAP(qubits[q_idx[0]], qubits[q_idx[1]]))
        elif name == "ccx":
            c_circuit.append(cirq_mod.CCX(qubits[q_idx[0]], qubits[q_idx[1]], qubits[q_idx[2]]))
        else:
            raise PlatformError("invalid_gate", f"Gate '{name}' is not supported by CirqAdapter.")

    if circuit.measurements:
        for m in circuit.measurements:
            c_circuit.append(cirq_mod.measure(qubits[m.qubit], key=str(m.clbit)))
    else:
        for q_i in range(circuit.num_qubits):
            c_circuit.append(cirq_mod.measure(qubits[q_i], key=str(q_i)))

    return c_circuit


class CirqAdapter(BackendAdapter):
    @property
    def name(self) -> str:
        return "cirq_simulator"

    def capabilities(self) -> dict[str, Any]:
        return {
            "max_qubits": 20,
            "supports_statevector": True,
            "supports_noise": True,
            "supported_gates": list(CIRQ_SUPPORTED_GATES),
        }

    def run(
        self,
        circuit: Circuit,
        shots: int = 1024,
        noise: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        if cirq is None:
            raise PlatformError("backend_unavailable", "Cirq is not installed in the current environment.")

        c_circuit = build_cirq_circuit(circuit, cirq)
        if noise:
            rate = float(noise.get("rate", noise.get("depolarizing_1q", 0.01)))
            rate = min(0.75, max(0.0, rate))
            c_circuit = c_circuit.with_noise(cirq.depolarize(p=rate))

        simulator = cirq.Simulator(seed=seed)
        try:
            result = simulator.run(c_circuit, repetitions=shots)
            key_count = circuit.num_clbits if circuit.measurements else circuit.num_qubits
            keys = [str(i) for i in range(key_count)]
            raw_counts = result.multi_measurement_histogram(keys=keys)

            normalized_counts: dict[str, int] = {}
            for bit_tuple, count in raw_counts.items():
                bitstring = "".join(str(b) for b in reversed(bit_tuple))
                normalized_counts[bitstring] = int(count)

            try:
                ver = version("cirq")
            except Exception:
                ver = getattr(cirq, "__version__", "unknown")

            return {
                "counts": normalized_counts,
                "backend": {
                    "name": self.name,
                    "version": ver,
                    "framework": "cirq",
                    "framework_version": ver,
                },
            }
        except PlatformError:
            raise
        except Exception as exc:
            raise PlatformError("backend_unavailable", f"Cirq simulation failed: {str(exc)}") from exc
