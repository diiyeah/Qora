"""End-to-end verification tests for Stage 1-5 Quantum Lab, Lessons, Hidden Tests, Tutor, Algorithms, and RBAC Analytics."""

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from services.api.adaptive.curriculum import CONCEPTS
from services.api.adaptive.storage import LearnerStorage
from services.api.main import app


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


def test_arbitrary_simulation_noise_sandbox_convert_and_analyze(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "phase3_sim.db"))
    bell = _circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)], "bell_demo")

    with TestClient(app) as client:
        # Week 1 strict contract on /v1/simulate must remain intact
        legacy_strict = client.post("/v1/simulate", json={"circuit": bell, "shots": 100, "extra_field": True})
        assert legacy_strict.status_code == 422
        assert legacy_strict.json()["error"]["type"] == "syntax"

        # Arbitrary circuit simulation with Aer noise & per-gate Bloch vectors
        sim_resp = client.post(
            "/v1/simulate/circuit",
            json={
                "circuit": bell,
                "backend": "aer",
                "shots": 1024,
                "seed": 42,
                "include_per_gate_states": True,
                "noise": {"depolarizing_1q": 0.04, "depolarizing_2q": 0.08},
            },
        )
        assert sim_resp.status_code == 200
        sim = sim_resp.json()
        assert abs(sim["ideal_probabilities"]["00"] - 0.5) < 1e-4
        assert abs(sim["ideal_probabilities"]["11"] - 0.5) < 1e-4
        assert sim["noise_analysis"]["hellinger_fidelity"] < 1.0
        # Initial state + 2 gates -> 3 per-gate Bloch snapshots; after CX qubit 0 purity r ~ 0
        assert len(sim["per_gate_states"]) == 3
        assert sim["per_gate_states"][-1][0]["r"] < 0.05

        # Analyze circuit with noisy vs ideal counts
        analyze_resp = client.post(
            "/v1/analyze",
            json={
                "circuit": bell,
                "ideal_counts": {"00": 512, "11": 512},
                "noisy_counts": sim["counts"],
            },
        )
        assert analyze_resp.status_code == 200
        assert analyze_resp.json()["metrics"]["cnot_count"] == 1
        assert "noise_sensitivity" in analyze_resp.json()

        # Round-trip /v1/convert: circuit -> qasm -> schema & circuit -> code -> schema
        qasm_resp = client.post("/v1/convert", json={"circuit": bell, "target_format": "qasm"})
        assert qasm_resp.status_code == 200
        qasm_text = qasm_resp.json()["converted"]
        assert "OPENQASM" in qasm_text

        schema_from_qasm = client.post("/v1/convert", json={"qasm": qasm_text, "target_format": "schema"})
        assert schema_from_qasm.status_code == 200
        assert len(schema_from_qasm.json()["converted"]["gates"]) == 2

        code_resp = client.post("/v1/convert", json={"circuit": bell, "target_format": "code"})
        assert code_resp.status_code == 200
        py_code = code_resp.json()["converted"]
        assert "QuantumCircuit(2, 2)" in py_code

        # Sandboxed Qiskit execution endpoint
        sb_resp = client.post(
            "/v1/sandbox/execute",
            json={"code": py_code, "backend": "aer", "shots": 256},
        )
        assert sb_resp.status_code == 200, f"Unexpected status {sb_resp.status_code}: {sb_resp.text} | code={py_code!r}"
        assert sb_resp.json()["circuit"]["num_qubits"] == 2
        assert abs(sb_resp.json()["results"]["ideal_probabilities"]["00"] - 0.5) < 1e-4


def test_structured_lessons_hidden_tests_depth_hints_and_insufficient_evidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "phase3_lessons.db"))
    with TestClient(app) as client:
        reg = client.post(
            "/v1/auth/register",
            json={
                "username": "lesson_learner",
                "password": "StrongPassword123",
                "display_name": "Lesson Learner",
                "role": "learner",
            },
        )
        assert reg.status_code == 201
        auth_data = reg.json()
        learner_id = auth_data["user"]["learner_id"]
        headers = {"Authorization": f"Bearer {auth_data['access_token']}"}

        # 1. All 9 structured lessons listed cleanly
        lessons_resp = client.get("/v1/lessons", params={"learner_id": learner_id})
        assert lessons_resp.status_code == 200
        lesson_items = lessons_resp.json()
        assert len(lesson_items) == len(CONCEPTS) == 9

        # Lesson detail excludes correct_index
        detail_resp = client.get(
            "/v1/lessons/lesson_qubits_and_states",
            params={"learner_id": learner_id},
        )
        assert detail_resp.status_code == 200
        detail_json = detail_resp.json()
        assert len(detail_json["lesson"]["mathematical_formulas"]) >= 1
        for q in detail_json["lesson"]["quiz_questions"]:
            assert "correct_index" not in q

        # Update stages & submit accurate quiz answers keyed by question_id -> completed + mastery gain
        for stg in ("explanation", "math", "visualization", "circuit", "practice"):
            stg_resp = client.post(
                "/v1/lessons/lesson_qubits_and_states/progress",
                headers=headers,
                json={"stage": stg},
            )
            assert stg_resp.status_code == 200

        quiz_map = {
            q["question_id"]: ans
            for q, ans in zip(detail_json["lesson"]["quiz_questions"], [1, 1], strict=True)
        }
        prog_resp = client.post(
            "/v1/lessons/lesson_qubits_and_states/progress",
            headers=headers,
            json={
                "stage": "quiz",
                "quiz_answers": quiz_map,
            },
        )
        assert prog_resp.status_code == 200
        prog_body = prog_resp.json()
        assert prog_body["progress"]["completed"] is True
        assert all(item["passed"] is True for item in prog_body["quiz_feedback"])
        assert prog_body["mastery_delta"] > 0.0

        # 2. Secret isolation on curriculum task with hidden tests & max_depth
        opt_task = client.get("/v1/curriculum/tasks/task_optimize_redundant_bell")
        assert opt_task.status_code == 200
        opt_json = opt_task.json()
        assert opt_json["hints"] == []
        assert opt_json["hint_count"] == 3
        assert opt_json["hidden_test_count"] >= 1
        assert all(tc["visibility"] == "visible" for tc in opt_json["visible_test_cases"])

        # Submit unoptimized redundant Bell circuit (fails depth <= 2 check)
        deep_bell = _circuit(
            2,
            2,
            [("h", [0], [], 0), ("z", [0], [], 1), ("z", [0], [], 2), ("cx", [0, 1], [], 3)],
            [(0, 0), (1, 1)],
            "task_optimize_redundant_bell",
        )
        fail_opt = client.post(
            "/v1/learning/challenges/evaluate",
            headers=headers,
            json={"task_id": "task_optimize_redundant_bell", "submission_type": "circuit", "circuit": deep_bell},
        )
        assert fail_opt.status_code == 200
        assert fail_opt.json()["attempt"]["passed"] is False

        # Submit optimal depth-2 Bell circuit -> passes both visible & hidden tests
        clean_bell = _circuit(
            2,
            2,
            [("h", [0], [], 0), ("cx", [0, 1], [], 1)],
            [(0, 0), (1, 1)],
            "task_optimize_redundant_bell",
        )
        pass_opt = client.post(
            "/v1/learning/challenges/evaluate",
            headers=headers,
            json={"task_id": "task_optimize_redundant_bell", "submission_type": "circuit", "circuit": clean_bell},
        )
        assert pass_opt.status_code == 200
        assert pass_opt.json()["attempt"]["passed"] is True
        assert pass_opt.json()["attempt"]["evaluation"]["earned_points"] == 100.0
        # Hidden test results are tracked cleanly without revealing internal target dictionaries
        test_results = pass_opt.json()["attempt"]["evaluation"]["test_results"]
        assert any(tr["visibility"] == "hidden" and tr["passed"] for tr in test_results)

        # 3. Insufficient-evidence handling (wrong gate without specific misconception signature)
        uncertain_attempt = client.post(
            f"/v1/learners/{learner_id}/attempts",
            headers=headers,
            json={
                "task_id": "task_bit_flip_x",
                "submission_type": "circuit",
                "circuit": _circuit(1, 1, [("h", [0], [], 0)], [(0, 0)], "task_bit_flip_x"),
            },
        )
        assert uncertain_attempt.status_code == 200
        att_data = uncertain_attempt.json()["attempt"]
        assert att_data["passed"] is False
        assert att_data["diagnosis_status"] == "insufficient_evidence"
        assert uncertain_attempt.json()["detected_misconceptions"] == []


def test_deterministic_ai_tutor_eight_algorithms_and_instructor_rbac(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QORA_DB_PATH", str(tmp_path / "phase3_tutor_algs.db"))
    with TestClient(app) as client:
        # 1. Circuit-aware tutor & step-by-step explainer
        explain_resp = client.post(
            "/v1/tutor/explain-circuit",
            json={
                "circuit": _circuit(2, 2, [("h", [0], [], 0), ("cx", [0, 1], [], 1)], [(0, 0), (1, 1)]),
                "use_llm": False,
            },
        )
        assert explain_resp.status_code == 200
        explain = explain_resp.json()
        assert explain["provider"] == "deterministic"
        assert explain["gate_count"] == 2
        assert len(explain["steps"]) == 2

        ask_resp = client.post(
            "/v1/tutor/ask",
            json={
                "question": "Why are my two qubits not entangled yet?",
                "task_id": "task_bell_phi_plus",
                "circuit": _circuit(2, 2, [("h", [0], [], 0)], [(0, 0), (1, 1)]),
                "use_llm": False,
            },
        )
        assert ask_resp.status_code == 200
        ask_body = ask_resp.json()
        assert ask_body["provider"] == "deterministic"
        assert len(ask_body["detected_issues"]) >= 1
        assert "reference_circuit" not in ask_body["answer"]

        # 2. Searchable 8-algorithm library + live simulation
        all_algs = client.get("/v1/algorithms")
        assert all_algs.status_code == 200
        algs = all_algs.json()
        assert len(algs) == 8

        shor_search = client.get("/v1/algorithms", params={"q": "Shor"})
        assert shor_search.status_code == 200
        assert shor_search.json()[0]["algorithm_id"] == "shor_demo"
        assert "educational" in shor_search.json()[0]["hardware_scope_note"].lower()

        for alg in algs:
            alg_id = alg["algorithm_id"]
            sim_alg = client.post(
                f"/v1/algorithms/{alg_id}/simulate",
                json={"shots": 512},
            )
            assert sim_alg.status_code == 200
            sim_data = sim_alg.json()
            assert abs(sum(sim_data["simulation"]["ideal_probabilities"].values()) - 1.0) < 1e-4
            assert len(sim_data["step_explanations"]) == len(sim_data["algorithm"]["circuit"]["gates"])

        # Parameterized variational sweep on VQE & QAOA
        vqe_sweep = client.post(
            "/v1/algorithms/vqe_demo/simulate",
            json={"params": [0.0, 3.14159265], "shots": 256},
        )
        assert vqe_sweep.status_code == 200
        vqe_sim = vqe_sweep.json()["simulation"]
        assert vqe_sim["ideal_probabilities"].get("01", 0.0) > 0.99
        assert vqe_sim["vqe_expectation_energy"] <= -0.99

        qaoa_sweep = client.post(
            "/v1/algorithms/qaoa_demo/simulate",
            json={"params": [0.7854, 0.3927], "shots": 256},
        )
        assert qaoa_sweep.status_code == 200
        assert "qaoa_cut_probability" in qaoa_sweep.json()["simulation"]

        # 3. Instructor cohort analytics RBAC & privacy
        unauth = client.get("/v1/instructor/analytics")
        assert unauth.status_code == 401

        student = client.post(
            "/v1/auth/register",
            json={
                "username": "student_rbac",
                "email": "student_secret@example.com",
                "password": "StudentPassword123",
                "display_name": "Student RBAC",
                "role": "learner",
            },
        ).json()
        forbidden = client.get(
            "/v1/instructor/analytics",
            headers={"Authorization": f"Bearer {student['access_token']}"},
        )
        assert forbidden.status_code == 403

        # Open self-registration as instructor without invite code must be rejected (403)
        uninvited_prof = client.post(
            "/v1/auth/register",
            json={
                "username": "uninvited_prof",
                "password": "ProfPassword123",
                "display_name": "Uninvited Prof",
                "role": "instructor",
            },
        )
        assert uninvited_prof.status_code == 403

        # Register instructor using persisted invite code
        invite = LearnerStorage(tmp_path / "phase3_tutor_algs.db").create_role_invite(
            role="instructor",
            created_by="test_setup",
            max_uses=1,
        )
        instructor_resp = client.post(
            "/v1/auth/register",
            json={
                "username": "prof_rbac",
                "password": "ProfPassword123",
                "display_name": "Professor Q",
                "role": "instructor",
                "invite_code": invite.invite_code,
            },
        )
        assert instructor_resp.status_code == 201
        instructor = instructor_resp.json()
        allowed = client.get(
            "/v1/instructor/analytics",
            headers={"Authorization": f"Bearer {instructor['access_token']}"},
        )
        assert allowed.status_code == 200
        cohort = allowed.json()
        assert cohort["total_learners"] >= 2
        assert len(cohort["concept_stats"]) == 9
        # Verify no sensitive student email or password hashes leaked into cohort response
        serialized = allowed.text
        assert "student_secret@example.com" not in serialized
        assert "password_hash" not in serialized
