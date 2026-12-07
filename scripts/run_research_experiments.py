"""CLI to run reproducible Stage 6 Experiments 1-4 and emit JSON and Markdown research reports."""

import argparse
import json
from pathlib import Path
from typing import Literal, cast

from packages.schema.adaptive import CohortType, ResearchExperimentsRequest, ResearchImportRequest
from services.api.adaptive.storage import LearnerStorage
from services.api.research.experiments import (
    run_benchmark_datasets_evaluation,
    run_stage6_research_evaluation,
)
from services.api.research.pipeline import import_research_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        choices=["synthetic_benchmark", "benchmark_datasets", "imported_dataset", "live_consented"],
        default="synthetic_benchmark",
        help="Explicitly choose synthetic_benchmark, benchmark_datasets (datasets/), imported_dataset, or live_consented SQLite cohort",
    )
    parser.add_argument("--partition", choices=["test", "validation", "train", "all"], default="test", help="Partition for --source=benchmark_datasets (default: test)")
    parser.add_argument("--db-path", default=None, help="Optional SQLite DB path")
    parser.add_argument("--dataset-id", default=None, help="Imported dataset ID when --source=imported_dataset")
    parser.add_argument("--input", default=None, help="Optional exported bundle JSON to validate+evaluate directly")
    parser.add_argument(
        "--cohort",
        action="append",
        choices=["synthetic", "developer_test", "pilot", "human_participant"],
        default=[],
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-json", default=None, help="Write machine-readable JSON report to file")
    parser.add_argument("--output-md", default=None, help="Write concise Markdown report to file")
    args = parser.parse_args()

    if args.source == "benchmark_datasets":
        report = run_benchmark_datasets_evaluation(partition=args.partition, seed=args.seed)
    else:
        storage = (
            LearnerStorage(db_path=args.db_path)
            if (args.db_path or args.source != "synthetic_benchmark" or args.input)
            else None
        )
        source = cast(Literal["synthetic_benchmark", "imported_dataset", "live_consented"], args.source)
        dataset_id = args.dataset_id

        if args.input:
            # Validate and load into temporary in-memory SQLite if no db-path was provided
            eval_storage = storage or LearnerStorage(":memory:")
            raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
            imp = import_research_dataset(eval_storage, ResearchImportRequest(bundle=raw))
            dataset_id = imp.summary.dataset_id
            source = "imported_dataset"
            storage = eval_storage

        report = run_stage6_research_evaluation(
            ResearchExperimentsRequest(
                source=source,
                dataset_id=dataset_id,
                cohort_types=cast(list[CohortType], args.cohort or ["human_participant"]),
                seed=args.seed,
            ),
            storage=storage,
        )

    if args.output_json:
        out_j = Path(args.output_json)
        out_j.parent.mkdir(parents=True, exist_ok=True)
        out_j.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    if args.output_md:
        out_m = Path(args.output_md)
        out_m.parent.mkdir(parents=True, exist_ok=True)
        out_m.write_text(report.markdown_summary, encoding="utf-8")

    print(report.markdown_summary)


if __name__ == "__main__":
    main()
