"""CLI to deterministically generate all 5 QORA synthetic research datasets (600 records), metadata, and ZIP."""

import argparse
import json

from services.api.research.dataset_generator import DEFAULT_DATASET_SEED, generate_all_research_datasets


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root-dir", default="datasets")
    parser.add_argument("--zip-output", default="exports/qora_quantum_research_datasets_v1.zip")
    parser.add_argument("--seed", type=int, default=DEFAULT_DATASET_SEED)
    args = parser.parse_args()

    result = generate_all_research_datasets(
        root_dir=args.root_dir,
        zip_output_path=args.zip_output,
        seed=args.seed,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
