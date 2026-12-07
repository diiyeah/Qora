# QORA Synthetic Quantum Research Datasets (`v1.0.0`)

## Overview & Strict Data Separation

This directory contains **5 deterministic, simulator-verified synthetic datasets (600 total records)** built for evaluating QORA's research modules without representing synthetic benchmarks as human learning data:

| Dataset | Directory / File | Count | Provenance Category |
|---|---|---:|---|
| 1. Quantum Circuit Benchmark | `datasets/quantum_circuits/circuits.jsonl` | 100 | Newly generated synthetic (Aer-verified) |
| 2. Fault-Injected Quantum Circuits | `datasets/circuit_errors/fault_cases.jsonl` | 200 | Newly generated synthetic faults |
| 3. Quantum Circuit Optimization | `datasets/optimization/benchmark_cases.jsonl` | 100 | Newly generated synthetic optimization |
| 4. Quantum Misconceptions | `datasets/misconceptions/labeled_cases.jsonl` | 100 | Newly generated synthetic examples |
| 5. Quantum Learning Assessments | `datasets/learning_assessments/questions.jsonl` | 100 | Newly generated synthetic items |

### Four-Category Provenance Boundary
1. **Newly Generated Synthetic Datasets (`datasets/*`, 600 records)**: All generated deterministically with fixed seed (`202606`), stamped `is_synthetic=true`, and verified via Qiskit `AerSimulator` / `Statevector` / `Operator`.
2. **Existing Curated QORA Content (`services/api/adaptive/curriculum.py`, `lessons.py`, `misconceptions.py`)**: 9 structured lessons, 21 challenges, and 9 misconception categories; kept strictly separated (zero verbatim overlap with the 100 assessment items).
3. **Public / External Datasets**: None currently bundled (`none`).
4. **Real Human-Participant Classroom Data**: **None collected or committed in this repository.** Real human-subject research requires institutional IRB/ethics approval and explicit consent via QORA's `participant_governance` pipeline (`services/api/research/pipeline.py`). **Experiment 4 never treats these synthetic datasets as student learning gains.**

## Reproducibility: Generation & Validation

```shell
# Deterministically regenerate all 600 records, metadata, synthetic manifests, and downloadable ZIP
python scripts/generate_research_datasets.py

# Validate record counts, schemas, unique IDs, zero duplicates, Qiskit/Aer execution, fault divergence, optimization equivalence, assessment answers, and zero cross-split leakage
python scripts/validate_research_datasets.py

# Run reproducible Experiments 1-3 on held-out 'test' partition (while keeping Experiment 4 isolated)
python scripts/run_research_experiments.py --source benchmark_datasets
```

## Split Methodology & Anti-Leakage Safeguards
Every record belongs to a lineage group (`split_group_id`) before deterministic `60% / 20% / 20%` (`train / validation / test`) assignment:
- **Cross-dataset lineage alignment**: Fault cases in `circuit_errors/fault_cases.jsonl` inherit `split_group_id` and `partition` directly from their `quantum_circuits/circuits.jsonl` source circuit, preventing mutated variants from leaking across partitions.
- **Automated Verification**: `scripts/validate_research_datasets.py` asserts zero `split_group_id` overlap across `train`, `validation`, and `test`, zero duplicate records, and zero verbatim prompt duplication against QORA's 21 challenges and 9 lesson quizzes.

## Limitations
- **Engineering Benchmarks Only**: 600 synthetic records provide deterministic capability coverage across QORA's algorithms, repair rules, optimizer passes, and question types—they are **not** statistical proof of classroom effectiveness or open-ended human student distributions.
- **Controlled Fault Space**: Synthetic fault injections explore modeled structural defects (`25` per fault category) rather than arbitrary unscripted novice syntax mistakes.
