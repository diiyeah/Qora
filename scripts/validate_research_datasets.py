"""CLI to validate all 5 QORA synthetic research datasets, simulator consistency, and split leakage."""

import argparse
import json

from services.api.research.dataset_validator import validate_all_research_datasets


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root-dir", default="datasets")
    parser.add_argument("--skip-simulator", action="store_true", help="Skip live Aer/Statevector re-execution")
    parser.add_argument("--json", action="store_true", help="Emit full JSON validation report")
    args = parser.parse_args()

    report = validate_all_research_datasets(
        root_dir=args.root_dir,
        verify_simulator=not args.skip_simulator,
    )
    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print(f"Dataset validation valid={report.valid} total_records={report.total_records}")
        for ds in report.datasets:
            print(
                f"  - {ds.dataset_key}: count={ds.actual_count}/{ds.expected_count} "
                f"sim_verified={ds.simulator_verified_count} splits={ds.split_counts.model_dump()} "
                f"groups={ds.unique_split_groups} passed={ds.passed}"
            )
            for err in ds.errors[:5]:
                print(f"      [ERROR] {err}")
        for gerr in report.global_errors:
            print(f"  [GLOBAL ERROR] {gerr}")
    if not report.valid:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
