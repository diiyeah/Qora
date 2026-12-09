"""Stage 2 acceptance tests: execution-verified circuit repair, optimization equivalence, diffs, and negative verification."""

import math
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from packages.schema.adaptive import RepairCircuitRequest
from packages.schema.models import Circuit
from services.api.adaptive.curriculum import TASKS_BY_ID
from services.api.adaptive.grader import grade_circuit_submission
from services.api.main import app
from services.api.tutor.repair import repair_circuit, simplify_circuit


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


def test_algebraic_simplification_and_unitary_equivalence_unit() -> None:
    # Redundant S-Sdg, double H, zero RX, and split RY(pi/4)+RY(pi/4) -> compact RY(pi/2), CX(0,1)
    noisy_red = Circuit.model_validate(
        _circuit(
            2,
            2,
            [
                ("h", [0], [], 0),
                ("h", [0], [], 1),
                ("s", [1], [], 0),
                ("sdg", [1], [], 1),
                ("rx", [0], [0.0], 2),
                ("ry", [0], [math.pi / 4.0], 3),
                ("ry", [0], [math.pi / 4.0], 4),
                ("cx", [0, 1], [], 5),
            ],
            [(0, 0), (1, 1)],
        )
    )
    simplified, rules = simplify_circuit(noisy_red)
    assert len(simplified.gates) == 2
    assert "remove_identity_rotation" in rules
    assert "cancel_h_h" in rules
    assert "cancel_s_sdg" in rules
    assert "merge_ry_rotations" in rules

    resp = repair_circuit(
        noisy_red,
        RepairCircuitRequest(circuit=noisy_red, mode="optimize", shots=512, seed=42),
    )
    assert resp.verified is True
    assert resp.status == "repaired_and_verified"
    assert resp.mode_used == "optimize"
    assert resp.state_fidelity is not None and resp.state_fidelity >= 0.9999
    assert resp.measurement_tvd is not None and resp.measurement_tvd <= 0.01
    assert resp.metrics_after is not None
    assert resp.metrics_after["total_gates"] == 2
    assert "--- original_circuit.py" in resp.code_diff
    assert "+++ repaired_circuit.py" in resp.code_diff
    assert any(c.check_name == "unitary_equivalence" and c.passed for c in resp.verification_checks)
    assert any(c.check_name == "aer_simulation_equivalence" and c.passed for c in resp.verification_checks)


def test_task_constrained_repair_fixes_misconceptions_and_respects_hidden_constraints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "stage2_repair.db"))

    with TestClient(app) as client:
        # 1. CNOT control-target reversal on task_cnot_control_flip
        reversed_cnot = _circuit(
            2,
            2,
            [("x", [0], [], 0), ("cx", [1, 0], [], 1)],
            [(0, 0), (1, 1)],
            "task_cnot_control_flip",
        )
        rep1 = client.post(
            "/v1/tutor/repair",
            json={"circuit": reversed_cnot, "task_id": "task_cnot_control_flip", "mode": "repair"},
        )
        assert rep1.status_code == 200
        d1 = rep1.json()
        assert d1["verified"] is True
        assert d1["status"] == "repaired_and_verified"
        assert "swap_cnot_control_target" in d1["rules_applied"]
        assert grade_circuit_submission(
            TASKS_BY_ID["task_cnot_control_flip"],
            Circuit.model_validate(d1["repaired_circuit"]),
        ).passed

        # 2. Missing measurements repaired safely on task_measure_superposition_code via Python code input
        code_res = client.post(
            "/v1/tutor/repair",
            json={
                "code": "from qiskit import QuantumCircuit\ncircuit = QuantumCircuit(1, 1)\ncircuit.h(0)\n",
                "task_id": "task_measure_superposition_code",
                "mode": "repair",
            },
        )
        assert code_res.status_code == 200
        d2 = code_res.json()
        assert d2["verified"] is True
        assert "add_missing_measurements" in d2["rules_applied"]
        assert "circuit.measure(0, 0)" in (d2["repaired_code"] or "")

        # 3. Unoptimized Bell circuit violates max_depth=2 -> repaired & passes hidden test without secret leak
        deep_bell = _circuit(
            2,
            2,
            [("h", [0], [], 0), ("z", [0], [], 1), ("z", [0], [], 2), ("cx", [0, 1], [], 3)],
            [(0, 0), (1, 1)],
            "task_optimize_redundant_bell",
        )
        rep3 = client.post(
            "/v1/tutor/repair",
            json={"circuit": deep_bell, "task_id": "task_optimize_redundant_bell", "mode": "auto"},
        )
        assert rep3.status_code == 200
        d3 = rep3.json()
        assert d3["verified"] is True
        assert d3["metrics_after"]["qiskit_depth"] <= 2
        assert "reference_circuit" not in d3["explanation"]
        assert "hid_opt_depth" not in d3["explanation"]
        assert grade_circuit_submission(
            TASKS_BY_ID["task_optimize_redundant_bell"],
            Circuit.model_validate(d3["repaired_circuit"]),
        ).passed

        # 4. Already-valid optimal circuit returns already_valid
        valid_bell = _circuit(
            2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_optimize_redundant_bell"
        )
        rep4 = client.post(
            "/v1/tutor/repair",
            json={"circuit": valid_bell, "task_id": "task_optimize_redundant_bell"},
        )
        assert rep4.status_code == 200
        assert rep4.json()["status"] == "already_valid"
        assert rep4.json()["verified"] is True


def test_repair_refuses_unverified_fix_and_enforces_stage1_ownership(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "stage2_negative.db"))

    with TestClient(app) as client:
        # Empty 3-qubit circuit on GHZ challenge compiles cleanly, MUST NOT claim verified repair!
        empty_ghz = _circuit(3, 3, [], [(0, 0), (1, 1), (2, 2)], "task_ghz_3_qubit")
        neg = client.post(
            "/v1/tutor/repair",
            json={"circuit": empty_ghz, "task_id": "task_ghz_3_qubit"},
        )
        assert neg.status_code == 200
        nd = neg.json()
        assert nd["verified"] is False
        assert nd["status"] == "no_verified_repair_found"
        assert nd["repaired_circuit"] is None
        assert nd["repaired_code"] is None

        # Workspace repair without task_id adds missing measurement cleanly while preserving state
        unmeas = _circuit(1, 1, [("h", [0], [], 0)], [])
        ws_rep = client.post("/v1/tutor/repair", json={"circuit": unmeas, "mode": "repair"})
        assert ws_rep.status_code == 200
        wd = ws_rep.json()
        assert wd["verified"] is True
        assert wd["status"] == "repaired_and_verified"
        assert len(wd["repaired_circuit"]["measurements"]) == 1

        # Stage 1 ownership check applies to /v1/tutor/repair when learner_id is supplied
        alice = client.post(
            "/v1/auth/register",
            json={"username": "alice_r", "display_name": "Alice R", "password": "Password1234"},
        ).json()
        bob = client.post(
            "/v1/auth/register",
            json={"username": "bob_r", "display_name": "Bob R", "password": "Password1234"},
        ).json()
        alice_h = {"Authorization": f"Bearer {alice['access_token']}"}
        assert (
            client.post(
                "/v1/tutor/repair",
                headers=alice_h,
                json={"learner_id": bob["user"]["learner_id"], "circuit": unmeas},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/tutor/repair",
                headers=alice_h,
                json={"learner_id": alice["user"]["learner_id"], "circuit": unmeas},
            ).status_code
            == 200
        )
