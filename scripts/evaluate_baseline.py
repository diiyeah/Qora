"""Generate reproducible Phase 3 research evaluation reports (Section 11 Experiments 1-4)."""

import argparse

from services.api.adaptive.evaluation import run_all_phase3_experiments, run_baseline_benchmark


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learners", type=int, default=30, help="Number of simulated learners per policy")
    parser.add_argument("--steps", type=int, default=24, help="Learning interactions per learner")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility")
    parser.add_argument(
        "--experiments",
        choices=["exp1", "all"],
        default="all",
        help="Run Experiment 1 baseline only or all Section 11 experiments",
    )
    parser.add_argument("--json", action="store_true", help="Emit full JSON report")
    args = parser.parse_args()

    if args.experiments == "exp1":
        report1 = run_baseline_benchmark(
            num_learners=args.learners,
            steps_per_learner=args.steps,
            seed=args.seed,
        )
        if args.json:
            print(report1.model_dump_json(indent=2))
            return
        print("Experiment 1: Adaptive Effectiveness")
        print(report1.summary)
        return

    full = run_all_phase3_experiments(
        num_learners=args.learners,
        steps_per_learner=args.steps,
        seed=args.seed,
    )
    if args.json:
        print(full.model_dump_json(indent=2))
        return

    print("Qora Phase 3 Research Evaluation Report (Section 11)")
    print("=" * 84)
    print("\n[Experiment 1] Adaptive Learning Effectiveness")
    print(full.experiment_1_adaptive_effectiveness.summary)
    header = (
        f"{'Policy':<25} {'Pre':>6} {'Post':>6} {'Gain':>7} {'CompRate':>9} "
        f"{'StepsToMast':>11} {'PrereqViol':>11}"
    )
    print(header)
    print("-" * len(header))
    for p in full.experiment_1_adaptive_effectiveness.policies:
        steps_str = f"{p.avg_steps_to_mastery:.2f}" if p.avg_steps_to_mastery is not None else "N/A"
        print(
            f"{p.policy_name:<25} {p.pre_test_score:>6.3f} {p.post_test_score:>6.3f} "
            f"{p.mean_mastery_gain:>+7.4f} {p.completion_rate:>9.3f} "
            f"{steps_str:>11} {p.prereq_violation_rate:>11.4f}"
        )

    e2 = full.experiment_2_misconception_detection
    print(f"\n[Experiment 2] Misconception Detection ({e2.total_cases} cases incl. insufficient_evidence)")
    print(
        f"Accuracy={e2.accuracy:.4f} | Macro Precision={e2.macro_precision:.4f} | "
        f"Macro Recall={e2.macro_recall:.4f} | Macro F1={e2.macro_f1:.4f}"
    )

    e3 = full.experiment_3_challenge_validation
    print(f"\n[Experiment 3] Challenge Generation & Validation ({e3.total_generated} generated)")
    print(
        f"GenSuccess={e3.generation_success_rate:.4f} | SchemaValid={e3.schema_validation_rate:.4f} | "
        f"AerSim={e3.simulation_success_rate:.4f} | TargetPass={e3.expected_behavior_pass_rate:.4f} | "
        f"DiffFit={e3.difficulty_appropriateness_rate:.4f} | InvalidReject={e3.invalid_candidate_rejection_rate:.4f}"
    )

    e4 = full.experiment_4_mastery_prediction
    print(f"\n[Experiment 4] Mastery Prediction Comparison (Rule-Based vs BKT)")
    print(e4.summary)

    e5 = full.experiment_5_recommendation_quality
    print(f"\n[Bonus Experiment] Personalized Recommendation Gap Targeting")
    print(e5.summary)


if __name__ == "__main__":
    main()
