"""Tests for replay verification and Research Experiments 1-4 (Phase 3 Section 11)."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from packages.schema.adaptive import CreateLearnerRequest, SubmitAttemptRequest
from services.api.adaptive.evaluation import (
    compute_binary_metrics,
    evaluate_learner_replay,
    run_all_phase3_experiments,
    run_baseline_benchmark,
)
from services.api.adaptive.service import AdaptiveLearningService
from services.api.adaptive.storage import LearnerStorage
from services.api.main import app


def test_compute_binary_metrics_exact() -> None:
    acc, brier, rmse, log_loss, auc = compute_binary_metrics(
        [1, 0, 1, 0],
        [0.9, 0.1, 0.8, 0.2],
    )
    assert acc == 1.0
    assert brier < 0.03
    assert rmse < 0.17
    assert log_loss < 0.2
    assert auc == 1.0


def test_replay_evaluation_determinism_and_bkt_metrics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "replay.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))
    storage = LearnerStorage(db_file)
    storage.create_learner(CreateLearnerRequest(learner_id="eval-user", display_name="Eval User"))
    service = AdaptiveLearningService(storage=storage)

    sequence = [
        ("task_bit_flip_x", True, 1.0, 0, "2026-03-01T10:00:00Z"),
        ("task_basis_measurement_quiz", True, 1.0, 0, "2026-03-01T10:05:00Z"),
        ("task_hadamard_plus", False, 0.2, 1, "2026-03-01T10:10:00Z"),
        ("task_hadamard_plus", True, 1.0, 0, "2026-03-02T10:00:00Z"),
        ("task_cnot_control_flip", True, 1.0, 0, "2026-03-02T10:10:00Z"),
        ("task_bell_phi_plus", True, 1.0, 1, "2026-03-12T10:00:00Z"),
    ]
    for task_id, passed, score, hints, ts in sequence:
        service.submit_attempt(
            "eval-user",
            SubmitAttemptRequest(
                task_id=task_id,
                submission_type="assessment",
                passed=passed,
                score=score,
                hints_used=hints,
                duration_seconds=30.0,
                submitted_at=ts,
            ),
        )

    replay = evaluate_learner_replay("eval-user", storage)
    assert replay.total_attempts == 6
    assert replay.determinism_verified is True
    assert replay.roc_auc is not None
    assert 0.0 <= replay.brier_score <= 1.0
    assert 0.0 <= replay.bkt_brier_score <= 1.0
    assert 0.0 <= replay.prereq_compliance_rate <= 1.0

    with TestClient(app) as client:
        resp = client.get("/v1/learners/eval-user/evaluation")
        assert resp.status_code == 200
        assert resp.json()["determinism_verified"] is True


def test_all_four_phase3_experiments_and_api_endpoint() -> None:
    report_a = run_baseline_benchmark(num_learners=16, steps_per_learner=24, seed=42)
    report_b = run_baseline_benchmark(num_learners=16, steps_per_learner=24, seed=42)
    assert report_a.model_dump() == report_b.model_dump()

    by_policy = {p.policy_name: p for p in report_a.policies}
    adaptive = by_policy["rule_based_adaptive"]
    bkt_pol = by_policy["bkt_adaptive"]
    linear = by_policy["fixed_linear_curriculum"]
    random_pol = by_policy["random_selection"]

    assert adaptive.prereq_violation_rate == 0.0
    assert bkt_pol.prereq_violation_rate == 0.0
    assert adaptive.mean_final_mastery > linear.mean_final_mastery
    assert adaptive.mean_final_mastery > random_pol.mean_final_mastery
    assert adaptive.mean_pass_rate > linear.mean_pass_rate

    full = run_all_phase3_experiments(num_learners=16, steps_per_learner=24, seed=42)
    assert full.experiment_2_misconception_detection.accuracy >= 0.90
    assert full.experiment_2_misconception_detection.macro_f1 >= 0.85
    assert full.experiment_3_challenge_validation.schema_validation_rate == 1.0
    assert full.experiment_3_challenge_validation.simulation_success_rate == 1.0
    assert full.experiment_3_challenge_validation.invalid_candidate_rejection_rate == 1.0
    assert full.experiment_3_challenge_validation.difficulty_appropriateness_rate == 1.0
    assert full.experiment_4_mastery_prediction.total_predictions > 0
    assert 0.0 <= full.experiment_4_mastery_prediction.rule_based_accuracy <= 1.0
    assert 0.0 <= full.experiment_4_mastery_prediction.bkt_accuracy <= 1.0
    assert full.experiment_4_mastery_prediction.summary
    exp5_policies = {
        p.policy_name: p for p in full.experiment_5_recommendation_quality.policies
    }
    assert exp5_policies["rule_based_recommender"].target_gap_hit_rate == 1.0
    assert (
        exp5_policies["rule_based_recommender"].target_gap_hit_rate
        > exp5_policies["static_fixed_sequence"].target_gap_hit_rate
    )

    with TestClient(app) as client:
        api_resp = client.post(
            "/v1/adaptive/experiments",
            json={"num_learners": 12, "steps_per_learner": 15, "seed": 7},
        )
        assert api_resp.status_code == 200
        body = api_resp.json()
        assert len(body["experiment_1_adaptive_effectiveness"]["policies"]) == 4
        assert body["experiment_3_challenge_validation"]["invalid_candidate_rejection_rate"] == 1.0
        assert "experiment_4_mastery_prediction" in body
        assert "experiment_5_recommendation_quality" in body
