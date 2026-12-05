"""Generate reproducible Phase 3 research evaluation reports (Experiments 1-4)."""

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
        help="Run Experiment 1 baseline only or all 4 Phase 3 experiments",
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

    print("Qora Phase 3 Research Evaluation Report (Experiments 1-4)")
    print("=" * 78)
    print("\n[Experiment 1] Adaptive Learning Effectiveness (Rule-Based vs BKT vs Static vs Random)")
    print(full.experiment_1_adaptive_effectiveness.summary)
    header = (
        f"{'Policy':<25} {'Mastery':>8} {'PassRate':>9} {'Mastered':>9} "
        f"{'PrereqViol':>11} {'Acc':>7} {'Brier':>7} {'AUC':>7}"
    )
    print(header)
    print("-" * len(header))
    for p in full.experiment_1_adaptive_effectiveness.policies:
        auc_str = f"{p.roc_auc:.4f}" if p.roc_auc is not None else "   N/A"
        print(
            f"{p.policy_name:<25} {p.mean_final_mastery:>8.4f} {p.mean_pass_rate:>9.4f} "
            f"{p.mastered_concepts_per_learner:>9.2f} {p.prereq_violation_rate:>11.4f} "
            f"{p.outcome_accuracy:>7.4f} {p.brier_score:>7.4f} {auc_str:>7}"
        )

    e2 = full.experiment_2_misconception_detection
    print(f"\n[Experiment 2] Misconception Detection ({e2.total_cases} labeled cases)")
    print(
        f"Accuracy={e2.accuracy:.4f} | Macro Precision={e2.macro_precision:.4f} | "
        f"Macro Recall={e2.macro_recall:.4f} | Macro F1={e2.macro_f1:.4f}"
    )

    e3 = full.experiment_3_challenge_validation
    print(f"\n[Experiment 3] Challenge Generation & Simulator Validation ({e3.total_generated} generated)")
    print(
        f"GenSuccess={e3.generation_success_rate:.4f} | SchemaValid={e3.schema_validation_rate:.4f} | "
        f"AerSim={e3.simulation_success_rate:.4f} | TargetPass={e3.expected_behavior_pass_rate:.4f} | "
        f"InvalidRejection={e3.invalid_candidate_rejection_rate:.4f}"
    )

    e4 = full.experiment_4_recommendation_quality
    print(f"\n[Experiment 4] Personalized Recommendation Quality ({e4.num_learners} learners)")
    print(e4.summary)


if __name__ == "__main__":
    main()
