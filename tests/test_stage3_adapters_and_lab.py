"""Stage 3 acceptance tests: gate parity across Aer/Cirq/PennyLane, OpenQASM round-trips, noise toggle, backend compare, workspaces, and repair UX APIs."""

import math
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from packages.schema.models import Circuit, Gate
from services.api.errors import PlatformError
from services.api.main import app
from services.api.simulate import cirq_adapter as cirq_mod
from services.api.simulate import pennylane as pl_mod
from services.api.simulate.cirq_adapter import CIRQ_SUPPORTED_GATES, CirqAdapter, build_cirq_circuit
from services.api.simulate.pennylane import (
    PENNYLANE_SUPPORTED_GATES,
    PennyLaneAdapter,
    apply_pennylane_gate,
)
from services.api.simulate.runner import simulate_arbitrary_circuit


def _circuit(
    num_qubits: int,
    num_clbits: int,
    gates: list[tuple[str, list[int], list[float], int]],
    measurements: list[tuple[int, int]],
    task_id: str | None = None,
) -> dict[str, Any]:
    return {
        "num_qubits": num_qubits,
        "num_clbits": num_clbits,
        "gates": [
            {"name": name, "qubits": qubits, "params": params, "layer": layer}
            for name, qubits, params, layer in gates
        ],
        "measurements": [{"qubit": q, "clbit": c} for q, c in measurements],
        "metadata": {"framework": "qiskit", "task_id": task_id},
    }


def _all_16_gates_circuit() -> Circuit:
    return Circuit.model_validate(
        _circuit(
            3,
            3,
            [
                ("h", [0], [], 0),
                ("x", [1], [], 0),
                ("y", [2], [], 0),
                ("z", [0], [], 1),
                ("s", [0], [], 2),
                ("sdg", [0], [], 3),
                ("t", [1], [], 1),
                ("tdg", [1], [], 2),
                ("rx", [0], [0.5], 4),
                ("ry", [1], [0.75], 3),
                ("rz", [2], [0.25], 1),
                ("p", [0], [math.pi / 3.0], 5),
                ("cx", [0, 1], [], 6),
                ("cz", [1, 2], [], 7),
                ("swap", [0, 2], [], 8),
                ("ccx", [0, 1, 2], [], 9),
            ],
            [(0, 0), (1, 1), (2, 2)],
        )
    )


def test_aer_ccx_sdg_tdg_p_cz_noise_and_openqasm_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "stage3_aer_qasm.db"))

    # 1. Verify 3-qubit CCX (Toffoli) + new gates on AerSimulator & OpenQASM round-trip
    toffoli = _circuit(
        3,
        3,
        [("x", [0], [], 0), ("x", [1], [], 0), ("ccx", [0, 1, 2], [], 1)],
        [(0, 0), (1, 1), (2, 2)],
    )
    extended_16 = _all_16_gates_circuit().model_dump(mode="json")

    with TestClient(app) as client:
        # Ideal Toffoli simulation -> 100% |111>
        ideal_res = client.post(
            "/v1/simulate/circuit",
            json={"circuit": toffoli, "backend": "aer", "shots": 256, "seed": 11},
        )
        assert ideal_res.status_code == 200
        assert ideal_res.json()["ideal_probabilities"]["111"] == pytest.approx(1.0)
        assert ideal_res.json()["noise_analysis"] is None

        # Noise toggle ON -> depolarizing error across 1q/2q/3q CCX lowers fidelity < 1.0
        noisy_res = client.post(
            "/v1/simulate/circuit",
            json={
                "circuit": toffoli,
                "backend": "aer",
                "shots": 1024,
                "seed": 11,
                "noise": {"type": "depolarizing", "rate": 0.05},
            },
        )
        assert noisy_res.status_code == 200
        assert noisy_res.json()["backend_info"]["noise_active"] is True
        assert noisy_res.json()["noise_analysis"]["hellinger_fidelity"] < 1.0

        # Export OpenQASM 2.0 preserving sdg, tdg, p, cz, ccx, and measurements
        qasm_resp = client.post("/v1/convert", json={"circuit": extended_16, "target_format": "qasm"})
        assert qasm_resp.status_code == 200
        qasm_text = qasm_resp.json()["converted"]
        for expected_tok in ("sdg", "tdg", "cz", "ccx", "measure q[0] -> c[0]"):
            assert expected_tok in qasm_text

        round_trip = client.post("/v1/convert", json={"qasm": qasm_text, "target_format": "schema"})
        assert round_trip.status_code == 200
        assert len(round_trip.json()["converted"]["gates"]) == 16
        assert len(round_trip.json()["converted"]["measurements"]) == 3


def test_cirq_adapter_all_16_gates_and_bit_ordering(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = {"h", "x", "y", "z", "s", "sdg", "t", "tdg", "rx", "ry", "rz", "p", "cx", "cz", "swap", "ccx"}
    assert set(CIRQ_SUPPORTED_GATES) == expected
    assert set(CirqAdapter().capabilities()["supported_gates"]) == expected

    # Exercise exact Cirq operation builders, parameter angles, qubit order, layer order, noise, and bit reversal
    ops_log: list[tuple[str, Any, Any]] = []

    class _FakeGate:
        def __init__(self, op_name: str, param: Any = None) -> None:
            self.op_name = op_name
            self.param = param

        def __call__(self, *qubits: int) -> tuple[str, Any, tuple[int, ...]]:
            entry = (self.op_name, self.param, qubits)
            return entry

        def __pow__(self, exponent: float) -> "_FakeGate":
            return _FakeGate(f"{self.op_name}**{exponent}", exponent)

    class _FakeCircuit:
        def __init__(self) -> None:
            self.ops: list[Any] = []
            self.noise_p: float | None = None

        def append(self, op: Any) -> None:
            self.ops.append(op)
            ops_log.append(op)

        def with_noise(self, channel: Any) -> "_FakeCircuit":
            self.noise_p = channel[1]
            return self

    class _FakeSimResult:
        def multi_measurement_histogram(self, keys: list[str]) -> dict[tuple[int, ...], int]:
            assert keys == ["0", "1", "2"]
            # Qiskit little-endian expects reversed tuple: (c0=1, c1=1, c2=0) -> "011"
            return {(1, 1, 0): 128}

    class _FakeSimulator:
        def __init__(self, seed: int | None = None) -> None:
            self.seed = seed

        def run(self, c_circuit: _FakeCircuit, repetitions: int) -> _FakeSimResult:
            assert repetitions == 128
            assert c_circuit.noise_p == pytest.approx(0.02)
            return _FakeSimResult()

    class _FakeCirq:
        __version__ = "1.4.0-mock"
        H = _FakeGate("H")
        X = _FakeGate("X")
        Y = _FakeGate("Y")
        Z = _FakeGate("Z")
        S = _FakeGate("S")
        T = _FakeGate("T")
        CNOT = _FakeGate("CNOT")
        CZ = _FakeGate("CZ")
        SWAP = _FakeGate("SWAP")
        CCX = _FakeGate("CCX")

        @staticmethod
        def LineQubit(i: int) -> int:
            return i

        @staticmethod
        def rx(theta: float) -> _FakeGate:
            return _FakeGate("RX", theta)

        @staticmethod
        def ry(theta: float) -> _FakeGate:
            return _FakeGate("RY", theta)

        @staticmethod
        def rz(theta: float) -> _FakeGate:
            return _FakeGate("RZ", theta)

        @staticmethod
        def ZPowGate(exponent: float) -> _FakeGate:
            return _FakeGate("ZPow", exponent)

        @staticmethod
        def Circuit() -> _FakeCircuit:
            return _FakeCircuit()

        @staticmethod
        def measure(q: int, key: str) -> tuple[str, str, tuple[int, ...]]:
            return ("MEASURE", key, (q,))

        @staticmethod
        def depolarize(p: float) -> tuple[str, float]:
            return ("depolarize", p)

        Simulator = _FakeSimulator

    circuit = _all_16_gates_circuit()
    built = build_cirq_circuit(circuit, _FakeCirq)
    assert any(op[0] == "S**-1" and op[2] == (0,) for op in built.ops)
    assert any(op[0] == "T**-1" and op[2] == (1,) for op in built.ops)
    assert any(op[0] == "ZPow" and op[1] == pytest.approx(1.0 / 3.0) and op[2] == (0,) for op in built.ops)
    assert any(op[0] == "CZ" and op[2] == (1, 2) for op in built.ops)
    assert any(op[0] == "CCX" and op[2] == (0, 1, 2) for op in built.ops)

    monkeypatch.setattr(cirq_mod, "cirq", _FakeCirq)
    out = CirqAdapter().run(circuit, shots=128, noise={"rate": 0.02}, seed=9)
    assert out["counts"] == {"011": 128}
    assert out["backend"]["framework"] == "cirq"

    # Unsupported gate triggers clear invalid_gate error
    empty_params: list[float] = []
    bad_gate_circuit = circuit.model_copy(
        update={"gates": [Gate.model_construct(name="unknown_x", qubits=[0], params=empty_params, layer=0)]}  # type: ignore[arg-type]
    )
    with pytest.raises(PlatformError) as exc_info:
        build_cirq_circuit(bad_gate_circuit, _FakeCirq)
    assert exc_info.value.error.type == "invalid_gate"


def test_pennylane_adapter_all_16_gates_and_noise_limitation(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = {"h", "x", "y", "z", "s", "sdg", "t", "tdg", "rx", "ry", "rz", "p", "cx", "cz", "swap", "ccx"}
    assert set(PENNYLANE_SUPPORTED_GATES) == expected
    caps = PennyLaneAdapter().capabilities()
    assert set(caps["supported_gates"]) == expected
    assert caps["supports_noise"] is True

    applied: list[tuple[str, Any, Any]] = []

    class _FakeQml:
        __version__ = "0.40.0-mock"

        @staticmethod
        def Hadamard(wires: int) -> None:
            applied.append(("H", None, wires))

        @staticmethod
        def PauliX(wires: int) -> None:
            applied.append(("X", None, wires))

        @staticmethod
        def PauliY(wires: int) -> None:
            applied.append(("Y", None, wires))

        @staticmethod
        def PauliZ(wires: int) -> None:
            applied.append(("Z", None, wires))

        @staticmethod
        def S(wires: int) -> None:
            applied.append(("S", None, wires))

        @staticmethod
        def T(wires: int) -> None:
            applied.append(("T", None, wires))

        @staticmethod
        def PhaseShift(angle: float, wires: int) -> None:
            applied.append(("PhaseShift", angle, wires))

        @staticmethod
        def RX(angle: float, wires: int) -> None:
            applied.append(("RX", angle, wires))

        @staticmethod
        def RY(angle: float, wires: int) -> None:
            applied.append(("RY", angle, wires))

        @staticmethod
        def RZ(angle: float, wires: int) -> None:
            applied.append(("RZ", angle, wires))

        @staticmethod
        def CNOT(wires: list[int]) -> None:
            applied.append(("CNOT", None, wires))

        @staticmethod
        def CZ(wires: list[int]) -> None:
            applied.append(("CZ", None, wires))

        @staticmethod
        def SWAP(wires: list[int]) -> None:
            applied.append(("SWAP", None, wires))

        @staticmethod
        def Toffoli(wires: list[int]) -> None:
            applied.append(("Toffoli", None, wires))

        @staticmethod
        def DepolarizingChannel(p: float, wires: int) -> None:
            applied.append(("DepolarizingChannel", p, wires))

        @staticmethod
        def device(name: str, wires: int, shots: int, seed: int | None = None) -> dict[str, Any]:
            return {"name": name, "wires": wires, "shots": shots, "seed": seed}

        @staticmethod
        def counts(wires: Any) -> dict[str, int]:
            return {"100": 64}

        @staticmethod
        def qnode(_dev: Any) -> Any:
            def decorator(fn: Any) -> Any:
                return fn
            return decorator

    circuit = _all_16_gates_circuit()
    for g in circuit.gates:
        apply_pennylane_gate(g, _FakeQml)

    assert ("PhaseShift", pytest.approx(-math.pi / 2.0), 0) in applied
    assert ("PhaseShift", pytest.approx(-math.pi / 4.0), 1) in applied
    assert ("PhaseShift", pytest.approx(math.pi / 3.0), 0) in applied
    assert ("CZ", None, [1, 2]) in applied
    assert ("Toffoli", None, [0, 1, 2]) in applied

    monkeypatch.setattr(pl_mod, "qml", _FakeQml)
    noisy_out = PennyLaneAdapter().run(circuit, shots=64, noise={"depolarizing_1q": 0.05})
    assert noisy_out["counts"] == {"001": 64}
    assert any(item[0] == "DepolarizingChannel" for item in applied)

    applied.clear()
    res = PennyLaneAdapter().run(circuit, shots=64, seed=3)
    assert res["counts"] == {"001": 64}
    assert res["backend"]["framework"] == "pennylane"

    # qbraid_local fallback works transparently via runner.py
    qb = simulate_arbitrary_circuit(circuit, backend="qbraid_local", shots=128, seed=5, include_per_gate_states=False)
    assert qb["backend_info"]["shots"] == 128


def test_workspace_persistence_and_stage2_repair_compatibility(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "stage3_ws.db"))
    monkeypatch.setenv("QORA_STRICT_AUTH", "true")

    bell = _circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)])
    red_bell = _circuit(2, 2, [("h", [0], [], 0), ("z", [0], [], 1), ("z", [0], [], 2), ("cx", [0, 1], [], 3)], [(0, 0), (1, 1)])

    with TestClient(app) as client:
        reg = client.post(
            "/v1/auth/register",
            json={"username": "ws_user", "display_name": "WS User", "password": "Password123"},
        ).json()
        headers = {"Authorization": f"Bearer {reg['access_token']}"}
        lid = reg["user"]["learner_id"]

        # Unauthenticated workspace save blocked in strict mode (401)
        assert client.post("/v1/workspaces", json={"name": "Anon", "circuit_schema": bell}).status_code == 401

        # Save & reload workspace scoped to authenticated learner
        save_ws = client.post(
            "/v1/workspaces",
            headers=headers,
            json={
                "name": "Bell Lab Stage 3",
                "learner_id": lid,
                "circuit_schema": bell,
                "code": "circuit = QuantumCircuit(2, 2)\n",
                "selected_backend": "aer",
            },
        )
        assert save_ws.status_code == 201
        ws_list = client.get("/v1/workspaces", headers=headers)
        assert ws_list.status_code == 200
        assert len(ws_list.json()) == 1
        assert ws_list.json()[0]["name"] == "Bell Lab Stage 3"

        # Verified repair preview workflow works with authenticated learner context
        rep = client.post(
            "/v1/tutor/repair",
            headers=headers,
            json={"learner_id": lid, "circuit": red_bell, "mode": "optimize"},
        )
        assert rep.status_code == 200
        assert rep.json()["verified"] is True
        assert rep.json()["metrics_after"]["total_gates"] == 2
