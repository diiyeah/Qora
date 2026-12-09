"""PennyLane simulator backend adapter covering all 16 QORA Circuit contract gates (ideal simulation only)."""

from importlib.metadata import version
import math
from typing import Any

try:
    import pennylane as qml
except ImportError:
    qml = None

from packages.schema.models import Circuit, Gate
from services.api.errors import PlatformError
from services.api.simulate.base import BackendAdapter

PENNYLANE_SUPPORTED_GATES: tuple[str, ...] = (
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


def apply_pennylane_gate(gate: Gate, qml_mod: Any) -> None:
    """Apply a single QORA Contract Gate onto a PennyLane QNode using Qiskit-matching conventions."""
    name = gate.name.lower()
    qubits = gate.qubits
    params = gate.params or []

    if name == "h":
        qml_mod.Hadamard(wires=qubits[0])
    elif name == "x":
        qml_mod.PauliX(wires=qubits[0])
    elif name == "y":
        qml_mod.PauliY(wires=qubits[0])
    elif name == "z":
        qml_mod.PauliZ(wires=qubits[0])
    elif name == "s":
        qml_mod.S(wires=qubits[0])
    elif name == "sdg":
        qml_mod.PhaseShift(-math.pi / 2.0, wires=qubits[0])
    elif name == "t":
        qml_mod.T(wires=qubits[0])
    elif name == "tdg":
        qml_mod.PhaseShift(-math.pi / 4.0, wires=qubits[0])
    elif name == "rx":
        qml_mod.RX(params[0], wires=qubits[0])
    elif name == "ry":
        qml_mod.RY(params[0], wires=qubits[0])
    elif name == "rz":
        qml_mod.RZ(params[0], wires=qubits[0])
    elif name == "p":
        qml_mod.PhaseShift(params[0], wires=qubits[0])
    elif name in {"cx", "cnot"}:
        qml_mod.CNOT(wires=[qubits[0], qubits[1]])
    elif name == "cz":
        qml_mod.CZ(wires=[qubits[0], qubits[1]])
    elif name == "swap":
        qml_mod.SWAP(wires=[qubits[0], qubits[1]])
    elif name == "ccx":
        qml_mod.Toffoli(wires=[qubits[0], qubits[1], qubits[2]])
    else:
        raise PlatformError("invalid_gate", f"Gate '{name}' is not supported by PennyLaneAdapter.")


class PennyLaneAdapter(BackendAdapter):
    @property
    def name(self) -> str:
        return "pennylane_default.qubit"

    def capabilities(self) -> dict[str, Any]:
        return {
            "max_qubits": 20,
            "supports_statevector": True,
            "supports_noise": True,
            "supported_gates": list(PENNYLANE_SUPPORTED_GATES),
        }

    def run(
        self,
        circuit: Circuit,
        shots: int = 1024,
        noise: dict[str, Any] | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        if qml is None:
            raise PlatformError("backend_unavailable", "PennyLane is not installed in the current environment.")
        dep1 = float((noise or {}).get("depolarizing_1q", 0.0) or 0.0)
        dep2 = float((noise or {}).get("depolarizing_2q", 0.0) or 0.0)
        use_noise = bool(noise) and (dep1 > 0.0 or dep2 > 0.0)
        device_name = "default.mixed" if use_noise else "default.qubit"

        try:
            dev = qml.device(device_name, wires=circuit.num_qubits, shots=shots, seed=seed)
        except TypeError:
            dev = qml.device(device_name, wires=circuit.num_qubits, shots=shots)

        ordered_gates = [
            g for _, g in sorted(enumerate(circuit.gates), key=lambda pair: (pair[1].layer, pair[0]))
        ]

        @qml.qnode(dev)  # type: ignore[untyped-decorator]
        def qnode_circuit() -> Any:
            for gate in ordered_gates:
                apply_pennylane_gate(gate, qml)
                if use_noise:
                    if len(gate.qubits) == 1 and dep1 > 0.0:
                        qml.DepolarizingChannel(dep1, wires=gate.qubits[0])
                    elif len(gate.qubits) >= 2 and dep2 > 0.0:
                        for q in gate.qubits:
                            qml.DepolarizingChannel(dep2, wires=q)

            if circuit.measurements:
                meas_wires = [m.qubit for m in circuit.measurements]
                return qml.counts(wires=meas_wires)
            return qml.counts(wires=range(circuit.num_qubits))

        try:
            raw_counts = qnode_circuit()
            normalized_counts: dict[str, int] = {}
            for bitstring, count in raw_counts.items():
                normalized_counts[str(bitstring)[::-1]] = int(count)

            try:
                ver = version("pennylane")
            except Exception:
                ver = getattr(qml, "__version__", "unknown")

            return {
                "counts": normalized_counts,
                "backend": {
                    "name": self.name,
                    "version": ver,
                    "framework": "pennylane",
                    "framework_version": ver,
                },
            }
        except PlatformError:
            raise
        except Exception as exc:
            raise PlatformError("backend_unavailable", f"PennyLane simulation failed: {str(exc)}") from exc
