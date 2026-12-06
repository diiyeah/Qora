"""Integration tests for auth, SQLite persistence, code/circuit grading, misconceptions, challenges, analytics, and recommendations."""

import math
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from packages.schema.adaptive import CreateLearnerRequest, SubmitAttemptRequest
from packages.schema.models import Circuit
from services.api.adaptive.curriculum import CONCEPTS, TASKS_BY_ID
from services.api.adaptive.grader import grade_circuit_submission
from services.api.adaptive.service import AdaptiveLearningService
from services.api.adaptive.storage import LearnerStorage
from services.api.main import app


def _circuit(
    num_qubits: int,
    num_clbits: int,
    gates: list[tuple[str, list[int], list[float], int]],
    measurements: list[tuple[int, int]],
    task_id: str,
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


def test_all_curated_circuit_and_code_tasks_grade_known_solutions() -> None:
    reference_solutions: dict[str, dict[str, Any]] = {
        "task_bit_flip_x": _circuit(1, 1, [("x", [0], [], 0)], [(0, 0)], "task_bit_flip_x"),
        "task_hadamard_plus": _circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], "task_hadamard_plus"),
        "task_minus_state_superposition": _circuit(
            1, 1, [("x", [0], [], 0), ("h", [0], [], 1)], [(0, 0)], "task_minus_state_superposition"
        ),
        "task_measure_superposition_code": _circuit(
            1, 1, [("h", [0], [], 0)], [(0, 0)], "task_measure_superposition_code"
        ),
        "task_ry_biased_superposition": _circuit(
            1, 1, [("ry", [0], [2.0 * math.pi / 3.0], 0)], [(0, 0)], "task_ry_biased_superposition"
        ),
        "task_cnot_control_flip": _circuit(
            2, 2, [("x", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_cnot_control_flip"
        ),
        "task_swap_qubits": _circuit(
            2, 2, [("x", [0], [], 0), ("swap", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_swap_qubits"
        ),
        "task_debug_cnot_order": _circuit(
            2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_debug_cnot_order"
        ),
        "task_bell_phi_plus": _circuit(
            2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_bell_phi_plus"
        ),
        "task_bell_psi_minus": _circuit(
            2,
            2,
            [("x", [0], [], 0), ("h", [0], [], 1), ("x", [1], [], 0), ("cx", [0, 1], [], 2)],
            [(0, 0), (1, 1)],
            "task_bell_psi_minus",
        ),
        "task_z_phase_interference": _circuit(
            1,
            1,
            [("h", [0], [], 0), ("z", [0], [], 1), ("h", [0], [], 2)],
            [(0, 0)],
            "task_z_phase_interference",
        ),
        "task_deutsch_balanced_oracle": _circuit(
            2,
            2,
            [("x", [1], [], 0), ("h", [0], [], 1), ("h", [1], [], 1), ("cx", [0, 1], [], 2), ("h", [0], [], 3)],
            [(0, 0), (1, 1)],
            "task_deutsch_balanced_oracle",
        ),
        "task_ghz_3_qubit": _circuit(
            3,
            3,
            [("h", [0], [], 0), ("cx", [0, 1], [], 1), ("cx", [0, 2], [], 2)],
            [(0, 0), (1, 1), (2, 2)],
            "task_ghz_3_qubit",
        ),
        "task_optimize_redundant_bell": _circuit(
            2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "task_optimize_redundant_bell"
        ),
    }

    circuit_or_code_tasks = [t for t in TASKS_BY_ID.values() if t.summary.task_type in {"circuit", "code"}]
    assert set(reference_solutions) == {t.summary.task_id for t in circuit_or_code_tasks}

    for task_id, payload in reference_solutions.items():
        feedback = grade_circuit_submission(TASKS_BY_ID[task_id], Circuit.model_validate(payload))
        assert feedback.passed, f"Expected {task_id} to pass, got: {feedback.feedback}"
        assert feedback.score == 1.0


def test_auth_register_login_me_and_logout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "auth.db"))

    with TestClient(app) as client:
        reg = client.post(
            "/v1/auth/register",
            json={
                "username": "alice_auth",
                "display_name": "Alice Auth",
                "email": "alice@qora.dev",
                "password": "secure-password-123",
                "experience_level": "beginner",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]
        assert reg.json()["user"]["learner_id"] == "alice_auth"
        assert len(reg.json()["profile"]["concept_mastery"]) == len(CONCEPTS)

        # Wrong password -> 401
        bad_login = client.post(
            "/v1/auth/login",
            json={"username_or_email": "alice@qora.dev", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        # Valid login via email
        login = client.post(
            "/v1/auth/login",
            json={"username_or_email": "alice@qora.dev", "password": "secure-password-123"},
        )
        assert login.status_code == 200
        login_token = login.json()["access_token"]

        me = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {login_token}"})
        assert me.status_code == 200
        assert me.json()["username"] == "alice_auth"

        prof_alias = client.get(
            "/v1/learners/profile",
            headers={"Authorization": f"Bearer {login_token}"},
        )
        assert prof_alias.status_code == 200
        assert prof_alias.json()["learner_id"] == "alice_auth"

        # Logout revokes session
        logout = client.post("/v1/auth/logout", headers={"Authorization": f"Bearer {login_token}"})
        assert logout.status_code == 204
        revoked = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {login_token}"})
        assert revoked.status_code == 401
        # Original token from register remains valid until logged out
        still_ok = client.get("/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert still_ok.status_code == 200


def test_persistent_flow_code_sandbox_misconceptions_and_challenges(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "qora_phase3.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))

    with TestClient(app) as client:
        # 1. Curriculum has all 9 spec concepts
        curr = client.get("/v1/curriculum")
        assert curr.status_code == 200
        assert len(curr.json()["concepts"]) == 9

        # 2. Create learner
        created = client.post(
            "/v1/learners",
            json={
                "learner_id": "alice-q",
                "display_name": "Alice Quantum",
                "experience_level": "beginner",
                "learning_goal": "Entanglement",
            },
        )
        assert created.status_code == 201
        assert created.json()["overall_mastery_percent"] == 0

        # 3. Initial recommendations suggest unlocked foundational concept
        rec0 = client.get("/v1/learners/alice-q/recommendations")
        assert rec0.status_code == 200
        items0 = rec0.json()["items"]
        assert all(item["concept_id"] == "qubits_and_states" for item in items0)

        # 4. Pass qubits_and_states tasks to unlock superposition & quantum_measurement
        pass1 = client.post(
            "/v1/learners/alice-q/attempts",
            json={
                "task_id": "task_bit_flip_x",
                "submission_type": "circuit",
                "circuit": _circuit(1, 1, [("x", [0], [], 0)], [(0, 0)], "task_bit_flip_x"),
                "submitted_at": "2026-02-01T10:05:00Z",
            },
        )
        assert pass1.status_code == 200
        assert pass1.json()["attempt"]["passed"] is True

        pass2 = client.post(
            "/v1/learners/alice-q/attempts",
            json={
                "task_id": "task_basis_measurement_quiz",
                "submission_type": "assessment",
                "selected_option": 2,
                "submitted_at": "2026-02-01T10:10:00Z",
            },
        )
        assert pass2.status_code == 200
        assert pass2.json()["attempt"]["passed"] is True

        prof = client.get("/v1/learners/alice-q").json()
        by_cid = {c["concept_id"]: c for c in prof["concept_mastery"]}
        assert by_cid["qubits_and_states"]["mastery_score"] >= 0.60
        assert by_cid["superposition"]["prerequisites_met"] is True
        assert by_cid["quantum_measurement"]["prerequisites_met"] is True

        # 5. Code sandbox submission (Feature 6B) on quantum_measurement
        code_pass = client.post(
            "/v1/learners/alice-q/attempts",
            json={
                "task_id": "task_measure_superposition_code",
                "submission_type": "code",
                "code": "circuit = QuantumCircuit(1, 1)\ncircuit.h(0)\ncircuit.measure(0, 0)\n",
                "submitted_at": "2026-02-01T10:12:00Z",
            },
        )
        assert code_pass.status_code == 200
        assert code_pass.json()["attempt"]["passed"] is True
        assert code_pass.json()["attempt"]["evaluation"]["compiled_circuit"]["num_qubits"] == 1

        # Forbidden sandbox term rejected cleanly
        bad_sandbox = client.post(
            "/v1/learners/alice-q/attempts",
            json={
                "task_id": "task_measure_superposition_code",
                "submission_type": "code",
                "code": "import os\ncircuit = QuantumCircuit(1, 1)\n",
            },
        )
        assert bad_sandbox.status_code == 422
        assert bad_sandbox.json()["error"]["type"] == "sandbox_violation"

        # 6. Misconception detection: submit reversed CNOT via code/circuit and verify diagnosis + recommendation
        mis_fail = client.post(
            "/v1/learners/alice-q/attempts",
            json={
                "task_id": "task_cnot_control_flip",
                "submission_type": "circuit",
                "circuit": _circuit(
                    2, 2, [("x", [0], [], 0), ("cx", [1, 0], [], 1)], [(0, 0), (1, 1)], "task_cnot_control_flip"
                ),
                "submitted_at": "2026-02-01T10:15:00Z",
            },
        )
        assert mis_fail.status_code == 200
        assert mis_fail.json()["attempt"]["passed"] is False
        detected = mis_fail.json()["detected_misconceptions"]
        assert len(detected) >= 1
        assert detected[0]["misconception_code"] == "cnot_control_target_reversal"

        # Trigger remediation on superposition via classical-state error
        for ts in ("2026-02-01T10:16:00Z", "2026-02-01T10:18:00Z"):
            bad_h = client.post(
                "/v1/learners/alice-q/attempts",
                json={
                    "task_id": "task_hadamard_plus",
                    "submission_type": "circuit",
                    "circuit": _circuit(1, 1, [("x", [0], [], 0)], [(0, 0)], "task_hadamard_plus"),
                    "submitted_at": ts,
                },
            )
            assert bad_h.status_code == 200
            assert bad_h.json()["detected_misconceptions"][0]["misconception_code"] == "superposition_as_classical_state"

        rem_recs = client.get(
            "/v1/learners/alice-q/recommendations",
            params={"as_of": "2026-02-01T10:20:00Z"},
        ).json()["items"]
        assert rem_recs[0]["concept_id"] == "superposition"
        assert rem_recs[0]["category"] == "remediate"

        # 7. Dynamic Challenge Generation & Deterministic Simulator Validation (Feature 5)
        gen_resp = client.post(
            "/v1/learning/challenges/generate",
            json={
                "learner_id": "alice-q",
                "concept_id": "superposition",
                "difficulty": 1,
                "category": "circuit_construction",
                "seed": 123,
            },
        )
        assert gen_resp.status_code == 201
        gen_data = gen_resp.json()
        assert gen_data["validation"]["valid"] is True
        assert gen_data["validation"]["simulation_succeeded"] is True
        assert gen_data["validation"]["reference_passed"] is True

        # Learner cannot inspect reference_circuit directly from public API (B2 Secret Isolation)
        gen_task_id = gen_data["challenge"]["task_id"]
        assert "reference_circuit" not in gen_data
        assert "correct_option_index" not in gen_data["challenge"]

        locked_sol = client.post(
            f"/v1/learning/challenges/{gen_task_id}/solution",
            json={"learner_id": "alice-q"},
        )
        assert locked_sol.status_code == 200
        assert locked_sol.json()["unlocked"] is False

        # Unlock progressive hints (levels 1 -> 2 -> 3), then solution becomes available
        for lvl in (1, 2, 3):
            h_resp = client.post(
                f"/v1/learning/challenges/{gen_task_id}/hint",
                json={"learner_id": "alice-q", "level": lvl, "use_llm": False},
            )
            assert h_resp.status_code == 200
            assert h_resp.json()["level"] == lvl

        unlocked_sol = client.post(
            f"/v1/learning/challenges/{gen_task_id}/solution",
            json={"learner_id": "alice-q"},
        )
        assert unlocked_sol.status_code == 200
        assert unlocked_sol.json()["unlocked"] is True
        gen_ref = unlocked_sol.json()["solution_circuit"]
        gen_submit = client.post(
            "/v1/learners/alice-q/attempts",
            json={
                "task_id": gen_task_id,
                "submission_type": "circuit",
                "circuit": gen_ref,
                "submitted_at": "2026-02-01T10:25:00Z",
            },
        )
        assert gen_submit.status_code == 200
        assert gen_submit.json()["attempt"]["passed"] is True

        # Active misconceptions for superposition should now be marked resolved
        unresolved_sup = [
            m
            for m in client.get("/v1/learners/alice-q/misconceptions?include_resolved=false").json()
            if m["concept_id"] == "superposition"
        ]
        assert len(unresolved_sup) == 0

        # 8. Analytics Dashboard endpoint (Feature 7)
        analytics = client.get("/v1/learners/alice-q/analytics")
        assert analytics.status_code == 200
        dash = analytics.json()
        assert dash["total_attempts"] == 7
        assert len(dash["concept_mastery"]) == 9
        assert len(dash["mastery_timeline"]) == 7
        assert len(dash["performance_by_difficulty"]) == 4

        # 9. Workspace persistence
        ws_create = client.post(
            "/v1/workspaces",
            json={
                "name": "Alice Bell Lab",
                "learner_id": "alice-q",
                "circuit_schema": _circuit(2, 2, [("h", [0], [], 0)], [(0, 0), (1, 1)], "ws"),
                "code": "circuit = QuantumCircuit(2, 2)",
                "selected_backend": "aer",
            },
        )
        assert ws_create.status_code == 201

    # 10. Verify SQLite persistence across fresh LearnerStorage
    fresh_storage = LearnerStorage(db_file)
    reloaded = fresh_storage.get_learner_profile("alice-q")
    assert reloaded.total_attempts == 7
    assert len(fresh_storage.get_misconceptions("alice-q", include_resolved=True)) >= 3
    assert fresh_storage.get_generated_task(gen_task_id) is not None
    assert len(fresh_storage.list_workspaces("alice-q")) == 1


def test_validate_challenge_endpoint_rejects_flawed_circuit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "val.db"))
    with TestClient(app) as client:
        bad_val = client.post(
            "/v1/learning/challenges/validate",
            json={
                "title": "Broken Challenge",
                "concept_id": "qubits_and_states",
                "difficulty": 1,
                "category": "circuit_construction",
                "task_type": "circuit",
                "prompt": "Should fail because reference does not prepare |1>.",
                "reference_circuit": _circuit(1, 1, [], [(0, 0)], "bad"),
                "target_probs_wire": {"1": 1.0},
            },
        )
        assert bad_val.status_code == 200
        assert bad_val.json()["valid"] is False
        assert bad_val.json()["reference_passed"] is False


def test_spaced_repetition_review_recommendation(tmp_path: Path) -> None:
    storage = LearnerStorage(tmp_path / "review.db")
    storage.create_learner(CreateLearnerRequest(learner_id="bob", display_name="Bob"))
    service = AdaptiveLearningService(storage=storage)
    for ts in ("2026-01-01T10:00:00Z", "2026-01-01T10:05:00Z"):
        service.submit_attempt(
            "bob",
            SubmitAttemptRequest(
                task_id="task_bit_flip_x",
                submission_type="circuit",
                circuit=Circuit.model_validate(_circuit(1, 1, [("x", [0], [], 0)], [(0, 0)], "task_bit_flip_x")),
                submitted_at=ts,
            ),
        )
    recs = service.get_recommendations("bob", limit=10, persist=False, as_of="2026-01-21T10:00:00Z")
    review_items = [item for item in recs.items if item.concept_id == "qubits_and_states"]
    assert review_items
    assert all(item.category == "review" for item in review_items)
