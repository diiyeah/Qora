"""Stage 6 tests: consent/withdrawal governance, PII stripping, export/import validation, and Experiments 1-4."""

from copy import deepcopy
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import pytest

from packages.schema.adaptive import (
    CohortAssignmentRequest,
    ConsentUpdateRequest,
    RegisterRequest,
    RepairCircuitRequest,
    ResearchExportRequest,
    ResearchExperimentsRequest,
    ResearchImportRequest,
    SubmitAttemptRequest,
)
from services.api.adaptive.curriculum import TASKS_BY_ID
from services.api.adaptive.service import AdaptiveLearningService
from services.api.adaptive.storage import LearnerStorage
from services.api.errors import PlatformError
from services.api.main import app
from services.api.research.experiments import (
    generate_synthetic_adaptive_learning_dataset,
    run_stage6_research_evaluation,
)
from services.api.research.pipeline import (
    export_research_dataset,
    import_research_dataset,
    validate_research_dataset_bundle,
)


def _create_isolated_storage(tmp_path: Path, name: str = "stage6.db") -> LearnerStorage:
    return LearnerStorage(db_path=tmp_path / name)


def _register_test_learner(
    storage: LearnerStorage,
    username: str,
    *,
    email: str | None = None,
) -> tuple[str, str]:
    auth = storage.register_user(
        RegisterRequest(
            username=username,
            display_name=f"Real Name {username}",
            email=email or f"{username}@university.example",
            password="StrongTestPassword!9",
            experience_level="beginner",
            role="learner",
        )
    )
    return auth.user.learner_id, auth.access_token


def test_consent_defaults_non_enrollment_ownership_and_withdrawal_purge(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "consent_test.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))
    monkeypatch.setenv("QORA_STRICT_AUTH", "true")

    storage = LearnerStorage(db_path=db_file)
    alice_id, alice_token = _register_test_learner(storage, "alice_consent")
    bob_id, bob_token = _register_test_learner(storage, "bob_declined")
    res_user = storage.bootstrap_privileged_user(
        username="researcher1",
        password="ResearchPassword!9",
        display_name="Principal Researcher",
        role="researcher",
    )
    res_auth = storage.authenticate_user(
        __import__("packages.schema.adaptive", fromlist=["LoginRequest"]).LoginRequest(
            username_or_email=res_user.username,
            password="ResearchPassword!9",
        )
    )

    # New accounts default to NOT enrolled
    alice_gov = storage.get_participant_governance(alice_id)
    assert alice_gov.consent_status == "not_requested"
    assert alice_gov.evaluation_participation is False
    assert alice_gov.cohort_type == "developer_test"
    assert alice_gov.pseudonym_id.startswith("p_")

    client = TestClient(app)

    # Unauthenticated consent check rejected (401), cross-learner update rejected (403)
    assert client.get(f"/v1/learners/{alice_id}/consent").status_code == 401
    assert (
        client.put(
            f"/v1/learners/{alice_id}/consent",
            headers={"Authorization": f"Bearer {bob_token}"},
            json={"consent_status": "granted", "consent_version": "irb-v1"},
        ).status_code
        == 403
    )

    # Assign cohort metadata as researcher; verify consent_status stays untouched
    coh_res = client.post(
        f"/v1/research/participants/{alice_id}/cohort",
        headers={"Authorization": f"Bearer {res_auth.access_token}"},
        json={"cohort_type": "pilot", "study_condition": "adaptive"},
    )
    assert coh_res.status_code == 200
    assert coh_res.json()["consent_status"] == "not_requested"
    assert coh_res.json()["evaluation_participation"] is False

    # Learner explicitly grants consent
    grant_res = client.put(
        f"/v1/learners/{alice_id}/consent",
        headers={"Authorization": f"Bearer {alice_token}"},
        json={"consent_status": "granted", "consent_version": "irb-v1"},
    )
    assert grant_res.status_code == 200
    assert grant_res.json()["consent_status"] == "granted"
    assert grant_res.json()["evaluation_participation"] is True
    assert grant_res.json()["consent_timestamp"] is not None

    # Bob declines; researcher still marks Bob in pilot cohort
    storage.assign_participant_cohort(bob_id, CohortAssignmentRequest(cohort_type="pilot", study_condition="static"))
    storage.update_participant_consent(bob_id, ConsentUpdateRequest(consent_status="declined", consent_version="irb-v1"))

    # Submit real activity + repair telemetry for both Alice and Bob
    service = AdaptiveLearningService(storage=storage)
    for lid in (alice_id, bob_id):
        service.submit_attempt(
            lid,
            SubmitAttemptRequest(
                task_id="task_bit_flip_x",
                submission_type="circuit",
                circuit=TASKS_BY_ID["task_bit_flip_x"].verification.reference_circuit,
                duration_seconds=22.0,
                assessment_phase="practice",
            ),
        )
        service.repair_circuit_request(
            RepairCircuitRequest(
                learner_id=lid,
                task_id="task_debug_cnot_order",
                mode="repair",
                use_llm=False,
            )
        )

    # Export pilot cohort with consent enforcement: includes ONLY Alice, excludes declined Bob!
    bundle = export_research_dataset(
        storage,
        ResearchExportRequest(dataset_version="1.0.0-pilot", cohort_types=["pilot"], require_consent=True),
    )
    assert bundle.metadata.inclusion_audit.participants_included == 1
    assert bundle.metadata.inclusion_audit.excluded_declined == 1
    assert len(bundle.learning_events) == 1
    assert bundle.learning_events[0].participant_id == alice_gov.pseudonym_id
    assert len(bundle.development_events) == 1
    assert bundle.development_events[0].repair_status == "repaired_and_verified"

    # Alice withdraws with purge_telemetry=True -> excluded from exports AND telemetry removed
    w_res = client.put(
        f"/v1/learners/{alice_id}/consent",
        headers={"Authorization": f"Bearer {alice_token}"},
        json={"consent_status": "withdrawn", "consent_version": "irb-v1", "purge_telemetry": True},
    )
    assert w_res.status_code == 200
    assert w_res.json()["consent_status"] == "withdrawn"
    assert w_res.json()["evaluation_participation"] is False
    assert w_res.json()["withdrawn_at"] is not None
    assert storage.list_development_ai_events(learner_id=alice_id) == []
    assert storage.get_attempts(alice_id) == []

    post_withdraw_bundle = export_research_dataset(
        storage,
        ResearchExportRequest(dataset_version="1.0.1-pilot", cohort_types=["pilot"], require_consent=True),
    )
    assert post_withdraw_bundle.metadata.inclusion_audit.participants_included == 0
    assert post_withdraw_bundle.metadata.inclusion_audit.excluded_withdrawn == 1
    assert post_withdraw_bundle.learning_events == []
    assert post_withdraw_bundle.development_events == []


def test_export_excludes_pii_and_secrets_and_round_trips_on_import(tmp_path: Path) -> None:
    src_storage = _create_isolated_storage(tmp_path, "src.db")
    dst_storage = _create_isolated_storage(tmp_path, "dst.db")

    # Synthetic/test cohort separation check + PII verification
    syn_id, _ = _register_test_learner(src_storage, "syn_user", email="secret_syn@example.com")
    hum_id, _ = _register_test_learner(src_storage, "hum_user", email="real_student@university.edu")

    src_storage.assign_participant_cohort(
        syn_id, CohortAssignmentRequest(cohort_type="synthetic", study_condition="adaptive")
    )
    src_storage.update_participant_consent(
        syn_id, ConsentUpdateRequest(consent_status="granted", consent_version="syn-v1")
    )
    src_storage.assign_participant_cohort(
        hum_id, CohortAssignmentRequest(cohort_type="human_participant", study_condition="adaptive")
    )
    src_storage.update_participant_consent(
        hum_id, ConsentUpdateRequest(consent_status="granted", consent_version="irb-v1")
    )

    service = AdaptiveLearningService(storage=src_storage)
    for lid in (syn_id, hum_id):
        service.submit_attempt(
            lid,
            SubmitAttemptRequest(
                task_id="task_bit_flip_x",
                submission_type="circuit",
                circuit=TASKS_BY_ID["task_bit_flip_x"].verification.reference_circuit,
                duration_seconds=18.5,
                assessment_phase="post_test",
            ),
        )
        src_storage.upsert_lesson_progress(
            learner_id=lid,
            lesson_id="lesson_qubits_and_states",
            stage="quiz",
            quiz_score=1.0,
        )
        service.repair_circuit_request(
            RepairCircuitRequest(
                learner_id=lid,
                circuit=TASKS_BY_ID["task_optimize_redundant_bell"].summary.starter_circuit,
                mode="optimize",
            )
        )

    # Export strictly human_participant cohort
    hum_bundle = export_research_dataset(
        src_storage,
        ResearchExportRequest(dataset_version="2026.01-human", cohort_types=["human_participant"]),
    )
    assert hum_bundle.metadata.cohort_type == "human_participant"
    assert hum_bundle.metadata.inclusion_audit.participants_included == 1
    assert hum_bundle.metadata.inclusion_audit.excluded_cohort_mismatch == 1

    serialized = hum_bundle.model_dump_json()
    for forbidden_str in (
        "hum_user",
        "syn_user",
        "real_student@university.edu",
        "secret_syn@example.com",
        "Real Name",
        "pbkdf2_sha256$",
        "StrongTestPassword",
    ):
        assert forbidden_str not in serialized

    # Import round trip into destination DB
    raw_dict = hum_bundle.model_dump(mode="json")
    imp_resp = import_research_dataset(dst_storage, ResearchImportRequest(bundle=raw_dict))
    assert imp_resp.valid is True
    assert imp_resp.summary.cohort_type == "human_participant"
    assert imp_resp.summary.learning_event_count == len(hum_bundle.learning_events)
    assert imp_resp.summary.development_event_count == len(hum_bundle.development_events)

    reloaded = dst_storage.get_imported_research_dataset(hum_bundle.metadata.dataset_id)
    assert reloaded.metadata.checksum_sha256 == hum_bundle.metadata.checksum_sha256
    assert reloaded.learning_events == hum_bundle.learning_events
    assert reloaded.development_events == hum_bundle.development_events


def test_import_validation_rejects_malformed_duplicate_tampered_pii_and_mixed_cohorts(
    tmp_path: Path,
) -> None:
    storage = _create_isolated_storage(tmp_path, "val.db")
    base_bundle = generate_synthetic_adaptive_learning_dataset(learners_per_condition=3, steps=4, seed=7)
    base_raw = base_bundle.model_dump(mode="json")

    # 1. Schema version mismatch
    bad_ver = deepcopy(base_raw)
    bad_ver["metadata"]["schema_version"] = "qora.research.v0"
    b_obj, issues = validate_research_dataset_bundle(bad_ver)
    assert b_obj is None
    assert any(i.code == "UNSUPPORTED_SCHEMA_VERSION" for i in issues)

    # 2. Checksum tamper rejection
    bad_chk = deepcopy(base_raw)
    bad_chk["learning_events"][0]["score"] = 0.1234
    b_obj, issues = validate_research_dataset_bundle(bad_chk, verify_checksum=True)
    assert b_obj is None
    assert any(i.code == "CHECKSUM_MISMATCH" for i in issues)

    # 3. Direct identifier / secret injection rejection
    bad_pii = deepcopy(base_raw)
    bad_pii["learning_events"][0]["email"] = "leak@school.edu"
    b_obj, issues = validate_research_dataset_bundle(bad_pii, verify_checksum=False)
    assert b_obj is None
    assert any(i.code == "FORBIDDEN_PII_OR_SECRET_KEY" for i in issues)

    # 4. Duplicate event_id rejection
    bad_dup = deepcopy(base_raw)
    dup_ev = deepcopy(bad_dup["learning_events"][0])
    bad_dup["learning_events"].append(dup_ev)
    bad_dup["metadata"]["learning_event_count"] = len(bad_dup["learning_events"])
    b_obj, issues = validate_research_dataset_bundle(bad_dup, verify_checksum=False)
    assert b_obj is None
    assert any(i.code == "DUPLICATE_EVENT_ID" for i in issues)

    # 5. Mixed cohort rejection when bundle declares human_participant
    bad_mix = deepcopy(base_raw)
    bad_mix["metadata"]["cohort_type"] = "human_participant"
    b_obj, issues = validate_research_dataset_bundle(bad_mix, verify_checksum=False, allow_mixed_cohorts=False)
    assert b_obj is None
    assert any(i.code == "PROVENANCE_MISMATCH" for i in issues)

    # 6. Malformed inconsistent event (correct=True, score=0.0)
    bad_inc = deepcopy(base_raw)
    bad_inc["learning_events"][0]["correct"] = True
    bad_inc["learning_events"][0]["score"] = 0.0
    b_obj, issues = validate_research_dataset_bundle(bad_inc, verify_checksum=False)
    assert b_obj is None
    assert any(i.code == "INCONSISTENT_RECORD" for i in issues)

    # 7. Duplicate dataset import raises HTTP 409 conflict
    import_research_dataset(storage, ResearchImportRequest(bundle=base_raw))
    with pytest.raises(PlatformError) as exc_info:
        import_research_dataset(storage, ResearchImportRequest(bundle=base_raw))
    assert exc_info.value.status_code == 409


def test_stage6_experiments_1_to_4_reproducible_metrics_and_missing_data_honesty(
    tmp_path: Path,
) -> None:
    r1 = run_stage6_research_evaluation(ResearchExperimentsRequest(source="synthetic_benchmark", seed=42))
    r2 = run_stage6_research_evaluation(ResearchExperimentsRequest(source="synthetic_benchmark", seed=42))

    # Reproducibility invariant (all deterministic metrics equal; wall-clock runtime >= 0)
    assert r1.is_synthetic_benchmark is True
    assert r1.cohort_type == "synthetic"
    assert r1.experiment_1_diagnosis == r2.experiment_1_diagnosis
    assert [
        s.model_copy(update={"mean_runtime_ms": 0.0}) for s in r1.experiment_2_repair.strategies
    ] == [s.model_copy(update={"mean_runtime_ms": 0.0}) for s in r2.experiment_2_repair.strategies]
    assert all(s.mean_runtime_ms >= 0.0 for s in r1.experiment_2_repair.strategies)
    assert [
        s.model_copy(update={"mean_runtime_ms": 0.0}) for s in r1.experiment_3_optimization.strategies
    ] == [s.model_copy(update={"mean_runtime_ms": 0.0}) for s in r2.experiment_3_optimization.strategies]
    assert all(s.mean_runtime_ms >= 0.0 for s in r1.experiment_3_optimization.strategies)
    assert r1.experiment_4_adaptive_learning == r2.experiment_4_adaptive_learning
    assert r1.missing_data_summary == r2.missing_data_summary

    # Experiment 1: Circuit-grounded outperforms generic ungrounded baseline
    e1 = r1.experiment_1_diagnosis
    generic_m = next(s for s in e1.strategies if s.strategy_name == "generic_ungrounded_diagnosis")
    grounded_m = next(s for s in e1.strategies if s.strategy_name == "circuit_grounded_diagnosis")
    assert grounded_m.accuracy > generic_m.accuracy
    assert grounded_m.macro_f1 > generic_m.macro_f1
    assert grounded_m.accuracy_ci.lower <= grounded_m.accuracy <= grounded_m.accuracy_ci.upper

    # Experiment 2: Execution-guided repair distinguishes equivalence from task correctness & avoids unverified emissions
    e2 = r1.experiment_2_repair
    oneshot_r = next(s for s in e2.strategies if s.strategy_name == "one_shot_unverified_repair")
    guided_r = next(s for s in e2.strategies if s.strategy_name == "execution_guided_verified_repair")
    assert guided_r.task_correctness_rate > oneshot_r.task_correctness_rate
    assert guided_r.verification_failure_rate == 0.0
    assert oneshot_r.verification_failure_rate > 0.0
    # Equivalence to broken input must not equal task correctness
    assert guided_r.task_correctness_rate != guided_r.circuit_equivalence_rate

    # Experiment 3: Optimization reduces gates/depth while maintaining equivalence
    e3 = r1.experiment_3_optimization
    qora_opt = next(s for s in e3.strategies if s.strategy_name == "qora_verified_optimization")
    std_opt = next(s for s in e3.strategies if s.strategy_name == "standard_deterministic_optimization")
    assert qora_opt.equivalence_preserved_rate == 1.0
    assert qora_opt.mean_gate_reduction_pct > 0.0
    assert qora_opt.mean_gate_reduction_pct >= std_opt.mean_gate_reduction_pct

    # Experiment 4 on uncontrolled observational data + missing fields: must NEVER fabricate gains or significance
    storage = _create_isolated_storage(tmp_path, "obs.db")
    obs_id, _ = _register_test_learner(storage, "obs_student")
    storage.assign_participant_cohort(
        obs_id, CohortAssignmentRequest(cohort_type="human_participant", study_condition="observational")
    )
    storage.update_participant_consent(
        obs_id, ConsentUpdateRequest(consent_status="granted", consent_version="irb-v1")
    )
    AdaptiveLearningService(storage=storage).submit_attempt(
        obs_id,
        SubmitAttemptRequest(
            task_id="task_bit_flip_x",
            submission_type="circuit",
            circuit=TASKS_BY_ID["task_bit_flip_x"].verification.reference_circuit,
            duration_seconds=12.0,
            assessment_phase="practice",
        ),
    )
    live_report = run_stage6_research_evaluation(
        ResearchExperimentsRequest(source="live_consented", cohort_types=["human_participant"]),
        storage=storage,
    )
    assert live_report.is_synthetic_benchmark is False
    assert live_report.cohort_type == "human_participant"
    assert live_report.experiment_4_adaptive_learning.comparative_design_supported is False
    assert live_report.experiment_4_adaptive_learning.causal_claim_permitted is False
    assert live_report.experiment_4_adaptive_learning.hedges_g is None
    assert live_report.experiment_4_adaptive_learning.missing_data_counts["missing_pre_test_participants"] == 1
    # Must NOT substitute synthetic benchmark rows for empty live diagnosis/repair/optimization logs
    assert live_report.experiment_1_diagnosis.sample_size == 0
    assert live_report.experiment_2_repair.sample_size == 0
    assert live_report.experiment_3_optimization.sample_size == 0


def test_experiment_3_rejects_behavior_changing_optimization_credit_and_research_rbac(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "rbac_opt.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))
    monkeypatch.setenv("QORA_STRICT_AUTH", "true")

    storage = LearnerStorage(db_path=db_file)
    learner_id, learner_token = _register_test_learner(storage, "student_rbac")
    storage.assign_participant_cohort(
        learner_id, CohortAssignmentRequest(cohort_type="pilot", study_condition="observational")
    )
    storage.update_participant_consent(
        learner_id, ConsentUpdateRequest(consent_status="granted", consent_version="irb-v1")
    )
    # Record a behavior-changing "optimization" telemetry event that must NOT receive reduction credit
    storage.log_development_ai_event(
        learner_id=learner_id,
        event_type="optimization",
        repair_strategy="ai_assisted",
        repair_status="rejected_behavior_change",
        circuit_equivalent=False,
        task_correct=False,
        verified=False,
        gate_count_before=8,
        gate_count_after=2,
        depth_before=6,
        depth_after=2,
        cnot_count_before=2,
        cnot_count_after=0,
        execution_outcome="rejected",
        runtime_ms=4.5,
    )

    researcher = storage.bootstrap_privileged_user(
        username="res_rbac",
        password="ResearchPassword!9",
        display_name="Researcher RBAC",
        role="researcher",
    )
    res_auth = storage.authenticate_user(
        __import__("packages.schema.adaptive", fromlist=["LoginRequest"]).LoginRequest(
            username_or_email=researcher.username,
            password="ResearchPassword!9",
        )
    )

    client = TestClient(app)

    # Learner cannot access research export, import, dataset listing, or experiments
    assert client.get("/v1/research/datasets").status_code == 401
    assert (
        client.get(
            "/v1/research/datasets",
            headers={"Authorization": f"Bearer {learner_token}"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/v1/research/datasets/export",
            headers={"Authorization": f"Bearer {learner_token}"},
            json={"dataset_version": "1.0.0", "cohort_types": ["pilot"]},
        ).status_code
        == 403
    )

    # Researcher exports consented pilot cohort, imports it back cleanly, and runs Experiments 1-4 on it
    exp_res = client.post(
        "/v1/research/datasets/export",
        headers={"Authorization": f"Bearer {res_auth.access_token}"},
        json={"dataset_version": "1.0.0-rbac", "cohort_types": ["pilot"]},
    )
    assert exp_res.status_code == 200
    bundle_json: dict[str, Any] = exp_res.json()

    imp_res = client.post(
        "/v1/research/datasets/import",
        headers={"Authorization": f"Bearer {res_auth.access_token}"},
        json={"bundle": bundle_json},
    )
    assert imp_res.status_code == 201
    dataset_id = imp_res.json()["summary"]["dataset_id"]

    rep_res = client.post(
        "/v1/research/experiments",
        headers={"Authorization": f"Bearer {res_auth.access_token}"},
        json={"source": "imported_dataset", "dataset_id": dataset_id, "cohort_types": ["pilot"]},
    )
    assert rep_res.status_code == 200
    rep_body = rep_res.json()
    opt_report = rep_body["experiment_3_optimization"]
    assert opt_report["sample_size"] == 1
    assert opt_report["rejected_behavior_changing_count"] == 1
    assert opt_report["strategies"][0]["valid_optimization_rate"] == 0.0
    assert opt_report["strategies"][0]["mean_gate_reduction_pct"] == 0.0
    assert opt_report["strategies"][0]["mean_depth_reduction_pct"] == 0.0


def test_research_cli_round_trip_and_controlled_experiment_4_stats(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import subprocess
    import sys

    src_db = tmp_path / "cli_src.db"
    dst_db = tmp_path / "cli_dst.db"
    export_json = tmp_path / "exported_pilot.json"
    out_report_json = tmp_path / "report.json"
    out_report_md = tmp_path / "report.md"

    storage = LearnerStorage(db_path=src_db)
    service = AdaptiveLearningService(storage=storage)

    # Create controlled synthetic pilot pairs (2 adaptive, 2 static) with partial missing retention
    for idx, cond in enumerate(["adaptive", "adaptive", "static", "static"]):
        lid, _ = _register_test_learner(storage, f"cli_p_{idx}")
        storage.assign_participant_cohort(
            lid, CohortAssignmentRequest(cohort_type="pilot", study_condition=cond)  # type: ignore[arg-type]
        )
        storage.update_participant_consent(
            lid, ConsentUpdateRequest(consent_status="granted", consent_version="irb-v1")
        )
        # Pre-test (failing -> score 0.0)
        service.submit_attempt(
            lid,
            SubmitAttemptRequest(
                task_id="task_bit_flip_x",
                submission_type="assessment",
                passed=False,
                score=(0.20 if cond == "static" else 0.15) + (0.12 * (idx % 2)),
                duration_seconds=30.0,
                assessment_phase="pre_test",
            ),
        )
        # Practice & post-test (adaptive achieves higher post-test)
        post_circuit = (
            TASKS_BY_ID["task_bit_flip_x"].verification.reference_circuit
            if cond == "adaptive"
            else TASKS_BY_ID["task_bit_flip_x"].summary.starter_circuit
        )
        service.submit_attempt(
            lid,
            SubmitAttemptRequest(
                task_id="task_bit_flip_x",
                submission_type="circuit",
                circuit=post_circuit,
                duration_seconds=25.0 if cond == "adaptive" else 45.0,
                assessment_phase="post_test",
            ),
        )
        if idx % 2 == 0:
            service.submit_attempt(
                lid,
                SubmitAttemptRequest(
                    task_id="task_bit_flip_x",
                    submission_type="circuit",
                    circuit=post_circuit,
                    duration_seconds=20.0,
                    assessment_phase="delayed_retention",
                ),
            )

    repo_root = Path(__file__).resolve().parents[1]
    env = {**__import__("os").environ, "PYTHONPATH": str(repo_root)}

    # CLI export -> validate -> import -> run experiments
    subprocess.run(
        [
            sys.executable,
            "scripts/research_data.py",
            "--db-path",
            str(src_db),
            "export",
            "--cohort",
            "pilot",
            "--output",
            str(export_json),
        ],
        cwd=repo_root,
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "scripts/research_data.py", "validate", "--input", str(export_json)],
        cwd=repo_root,
        env=env,
        check=True,
    )
    subprocess.run(
        [
            sys.executable,
            "scripts/research_data.py",
            "--db-path",
            str(dst_db),
            "import",
            "--input",
            str(export_json),
        ],
        cwd=repo_root,
        env=env,
        check=True,
    )
    exported_payload = json.loads(export_json.read_text(encoding="utf-8"))
    ds_id = exported_payload["metadata"]["dataset_id"]

    subprocess.run(
        [
            sys.executable,
            "scripts/run_research_experiments.py",
            "--source",
            "imported_dataset",
            "--db-path",
            str(dst_db),
            "--dataset-id",
            ds_id,
            "--cohort",
            "pilot",
            "--output-json",
            str(out_report_json),
            "--output-md",
            str(out_report_md),
        ],
        cwd=repo_root,
        env=env,
        check=True,
    )

    rep = json.loads(out_report_json.read_text(encoding="utf-8"))
    e4 = rep["experiment_4_adaptive_learning"]
    assert e4["comparative_design_supported"] is True
    assert e4["causal_claim_permitted"] is False
    assert e4["missing_data_counts"]["missing_retention_participants"] == 2
    assert e4["between_group_gain_difference"] > 0.0
    assert e4["hedges_g"] is not None
    assert e4["p_value_approx"] is not None
    assert out_report_md.exists() and "Experiment 4 — Adaptive Learning" in out_report_md.read_text(encoding="utf-8")


def test_experiment_3_no_survivorship_bias_and_v4_to_v5_migration_compatibility(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import sqlite3

    # 1. Experiment 3 survivorship bias check on recorded optimization bundle (1 valid 50% + 1 unsafe 75% -> 25% mean)
    bias_db = tmp_path / "bias.db"
    bias_storage = LearnerStorage(db_path=bias_db)
    lid, _ = _register_test_learner(bias_storage, "bias_user")
    bias_storage.assign_participant_cohort(
        lid, CohortAssignmentRequest(cohort_type="pilot", study_condition="observational")
    )
    bias_storage.update_participant_consent(
        lid, ConsentUpdateRequest(consent_status="granted", consent_version="irb-v1")
    )
    bias_storage.log_development_ai_event(
        learner_id=lid,
        event_type="optimization",
        repair_strategy="ai_assisted",
        repair_status="repaired_and_verified",
        circuit_equivalent=True,
        task_correct=True,
        verified=True,
        gate_count_before=4,
        gate_count_after=2,
        depth_before=4,
        depth_after=2,
        cnot_count_before=2,
        cnot_count_after=2,
        execution_outcome="success",
        runtime_ms=3.0,
    )
    bias_storage.log_development_ai_event(
        learner_id=lid,
        event_type="optimization",
        repair_strategy="ai_assisted",
        repair_status="rejected_behavior_change",
        circuit_equivalent=False,
        task_correct=False,
        verified=False,
        gate_count_before=8,
        gate_count_after=2,
        depth_before=6,
        depth_after=2,
        cnot_count_before=2,
        cnot_count_after=0,
        execution_outcome="rejected",
        runtime_ms=2.0,
    )
    bias_report = run_stage6_research_evaluation(
        ResearchExperimentsRequest(source="live_consented", cohort_types=["pilot"]),
        storage=bias_storage,
    )
    opt_s = bias_report.experiment_3_optimization.strategies[0]
    assert bias_report.experiment_3_optimization.rejected_behavior_changing_count == 1
    assert opt_s.valid_optimization_rate == 0.5
    assert opt_s.equivalence_preserved_rate == 0.5
    assert opt_s.mean_gate_reduction_pct == 25.0  # (50% + 0%) / 2, NEVER 50%

    # 2. Legacy v1-v4 SQLite database migrates cleanly to v5 with non-enrolled defaults & delete cascade
    legacy_db = tmp_path / "legacy_v4.db"
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL);
        INSERT INTO schema_migrations VALUES ('v1_core_adaptive', '2026-01-01T00:00:00Z');
        INSERT INTO schema_migrations VALUES ('v2_auth_misconceptions_challenges_bkt', '2026-01-01T00:00:00Z');
        INSERT INTO schema_migrations VALUES ('v3_lessons_hints_hidden_tests', '2026-01-01T00:00:00Z');
        INSERT INTO schema_migrations VALUES ('v4_role_invites_and_ownership', '2026-01-01T00:00:00Z');

        CREATE TABLE learners (
            learner_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            email TEXT,
            experience_level TEXT NOT NULL,
            learning_goal TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE concept_mastery (
            learner_id TEXT NOT NULL,
            concept_id TEXT NOT NULL,
            mastery_score REAL NOT NULL,
            status TEXT NOT NULL,
            confidence REAL NOT NULL,
            bkt_mastery REAL NOT NULL DEFAULT 0.15,
            attempt_count INTEGER NOT NULL,
            success_count INTEGER NOT NULL,
            consecutive_successes INTEGER NOT NULL,
            consecutive_failures INTEGER NOT NULL,
            last_practiced_at TEXT,
            rule_breakdown_json TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (learner_id, concept_id),
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE attempt_logs (
            attempt_id TEXT PRIMARY KEY,
            learner_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            primary_concept_id TEXT NOT NULL,
            concept_ids_json TEXT NOT NULL,
            submitted_at TEXT NOT NULL,
            passed INTEGER NOT NULL,
            score REAL NOT NULL,
            hints_used INTEGER NOT NULL,
            duration_seconds REAL NOT NULL,
            submission_type TEXT NOT NULL,
            circuit_json TEXT,
            evaluation_json TEXT NOT NULL,
            mastery_before_json TEXT NOT NULL,
            mastery_after_json TEXT NOT NULL,
            mastery_traces_json TEXT NOT NULL,
            diagnosis_status TEXT NOT NULL DEFAULT 'passed',
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE misconceptions (
            misconception_id TEXT PRIMARY KEY,
            learner_id TEXT NOT NULL,
            attempt_id TEXT,
            task_id TEXT,
            concept_id TEXT NOT NULL,
            misconception_code TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            confidence REAL NOT NULL,
            evidence_json TEXT NOT NULL,
            corrective_explanation TEXT NOT NULL,
            recommended_action TEXT NOT NULL,
            recommended_task_id TEXT,
            resolved INTEGER NOT NULL DEFAULT 0,
            detected_at TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE recommendation_logs (
            recommendation_id TEXT PRIMARY KEY,
            learner_id TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            strategy TEXT NOT NULL,
            items_json TEXT NOT NULL,
            learner_state_snapshot_json TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE workspaces (
            workspace_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            learner_id TEXT,
            circuit_schema_json TEXT NOT NULL,
            code TEXT NOT NULL,
            selected_backend TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE SET NULL
        );
        CREATE TABLE users (
            user_id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            email TEXT UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'learner',
            learner_id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            last_login_at TEXT,
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE learning_sessions (
            session_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            learner_id TEXT NOT NULL,
            started_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE challenges (
            challenge_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            concept_id TEXT NOT NULL,
            difficulty INTEGER NOT NULL,
            category TEXT NOT NULL,
            task_type TEXT NOT NULL,
            prompt TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            reference_circuit_json TEXT,
            correct_option_index INTEGER,
            verification_json TEXT NOT NULL,
            validation_report_json TEXT NOT NULL,
            created_for_learner_id TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (created_for_learner_id) REFERENCES learners(learner_id) ON DELETE SET NULL
        );
        CREATE TABLE ai_interactions (
            interaction_id TEXT PRIMARY KEY,
            learner_id TEXT,
            interaction_type TEXT NOT NULL,
            provider TEXT NOT NULL,
            prompt_summary TEXT NOT NULL,
            response_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE SET NULL
        );
        CREATE TABLE lesson_progress (
            learner_id TEXT NOT NULL,
            lesson_id TEXT NOT NULL,
            concept_id TEXT NOT NULL,
            completed_stages_json TEXT NOT NULL,
            quiz_score REAL,
            completed INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (learner_id, lesson_id),
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE hint_usage_logs (
            hint_log_id TEXT PRIMARY KEY,
            learner_id TEXT NOT NULL,
            task_id TEXT NOT NULL,
            hint_level INTEGER NOT NULL,
            requested_at TEXT NOT NULL,
            FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
        );
        CREATE TABLE role_invites (
            invite_id TEXT PRIMARY KEY,
            code_hash TEXT NOT NULL UNIQUE,
            role TEXT NOT NULL,
            created_by TEXT,
            max_uses INTEGER NOT NULL DEFAULT 1,
            used_count INTEGER NOT NULL DEFAULT 0,
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        INSERT INTO learners VALUES ('legacy-user', 'Legacy Student', 'legacy@old.edu', 'beginner', NULL, '2026-01-02T00:00:00Z', '2026-01-02T00:00:00Z');
        """
    )
    conn.execute(
        """
        INSERT INTO attempt_logs VALUES (
            'att_legacy1', 'legacy-user', 'task_bit_flip_x', 'qubits_and_states', '["qubits_and_states"]',
            '2026-01-02T00:05:00Z', 1, 1.0, 0, 15.0, 'circuit', NULL, ?, ?, ?, '[]', 'passed'
        )
        """,
        (
            json.dumps({"passed": True, "score": 1.0, "submission_type": "circuit", "feedback": "ok"}),
            json.dumps({"qubits_and_states": 0.1}),
            json.dumps({"qubits_and_states": 0.3}),
        ),
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("QORA_DB_PATH", str(legacy_db))
    migrated = LearnerStorage(db_path=legacy_db)

    gov = migrated.get_participant_governance("legacy-user")
    assert gov.consent_status == "not_requested"
    assert gov.evaluation_participation is False
    assert gov.cohort_type == "developer_test"

    atts = migrated.get_attempts("legacy-user")
    assert len(atts) == 1
    assert atts[0].assessment_phase == "practice"

    migrated.log_ai_interaction(
        learner_id="legacy-user",
        interaction_type="tutor_ask",
        provider="deterministic",
        prompt_summary="test deletion prompt",
        response_payload={},
    )
    migrated.delete_learner("legacy-user")
    assert migrated.list_participant_governance() == []
    assert migrated.list_development_ai_events(learner_id="legacy-user") == []
    check_conn = sqlite3.connect(legacy_db)
    assert check_conn.execute("SELECT COUNT(*) FROM ai_interactions").fetchone()[0] == 0
    check_conn.close()


