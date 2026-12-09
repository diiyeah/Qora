"""Automated validator for QORA's 5 synthetic quantum research datasets."""

import hashlib
import json
from pathlib import Path
from typing import Any

from qiskit.quantum_info import Operator

from services.api.adaptive.grader import circuit_without_measurements
from services.api.research.dataset_generator import (
    DEFAULT_MAX_TVD,
    DEFAULT_MIN_FIDELITY,
    _evaluate_behavioral_divergence,
    run_aer_and_statevector,
)
from services.api.research.dataset_schemas import (
    DatasetMetadataRecord,
    DatasetSplitCounts,
    DatasetValidationCheckSummary,
    DatasetValidationReport,
    FaultInjectedCircuitRecord,
    LearningAssessmentQuestionRecord,
    OptimizationBenchmarkRecord,
    QuantumCircuitBenchmarkRecord,
    SyntheticMisconceptionRecord,
)
from services.api.research.dataset_text_banks import EXISTING_CURATED_PROMPTS

EXPECTED_COUNTS: dict[str, tuple[str, int]] = {
    "quantum_circuits": ("circuits.jsonl", 100),
    "circuit_errors": ("fault_cases.jsonl", 200),
    "optimization": ("benchmark_cases.jsonl", 100),
    "misconceptions": ("labeled_cases.jsonl", 100),
    "learning_assessments": ("questions.jsonl", 100),
}


def _check_grouped_split_leakage(
    records: list[Any],
    *,
    dataset_key: str,
    errors: list[str],
) -> tuple[DatasetSplitCounts, int]:
    group_partitions: dict[str, set[str]] = {}
    counts = {"train": 0, "validation": 0, "test": 0}
    for r in records:
        counts[r.partition] += 1
        group_partitions.setdefault(r.split_group_id, set()).add(r.partition)
    for gid, parts in group_partitions.items():
        if len(parts) > 1:
            errors.append(
                f"[{dataset_key}] Split leakage: split_group_id '{gid}' appears across multiple partitions {sorted(parts)}."
            )
    if counts["train"] == 0 or counts["validation"] == 0 or counts["test"] == 0:
        errors.append(f"[{dataset_key}] Empty partition detected: {counts}.")
    return DatasetSplitCounts(**counts), len(group_partitions)


def _load_jsonl_and_metadata(
    root: Path,
    subdir: str,
    filename: str,
    model_cls: type[Any],
    errors: list[str],
) -> tuple[list[Any], DatasetMetadataRecord | None]:
    jsonl_path = root / subdir / filename
    meta_path = root / subdir / "metadata.json"
    if not jsonl_path.exists():
        errors.append(f"[{subdir}] Missing records file: {jsonl_path}")
        return [], None
    if not meta_path.exists():
        errors.append(f"[{subdir}] Missing metadata file: {meta_path}")
        return [], None

    raw_text = jsonl_path.read_text(encoding="utf-8")
    actual_checksum = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    meta = DatasetMetadataRecord.model_validate_json(meta_path.read_text(encoding="utf-8"))
    if meta.checksum_sha256 != actual_checksum:
        errors.append(
            f"[{subdir}] Checksum mismatch: metadata={meta.checksum_sha256[:12]}... != actual={actual_checksum[:12]}..."
        )
    if not meta.is_synthetic:
        errors.append(f"[{subdir}] Metadata must declare is_synthetic=true.")

    records: list[Any] = []
    for line_no, line in enumerate(raw_text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(model_cls.model_validate_json(line))
        except Exception as exc:
            errors.append(f"[{subdir}] Line {line_no} schema error: {exc}")
    if meta.record_count != len(records):
        errors.append(f"[{subdir}] Metadata record_count={meta.record_count} != actual={len(records)}.")
    return records, meta


def validate_all_research_datasets(
    *,
    root_dir: Path | str = Path("datasets"),
    verify_simulator: bool = True,
) -> DatasetValidationReport:
    """Run full automated validation over all 5 datasets, metadata, simulator execution, and split leakage."""
    root = Path(root_dir)
    global_errors: list[str] = []
    summaries: list[DatasetValidationCheckSummary] = []

    # 1. quantum_circuits (100)
    qc_errs: list[str] = []
    qc_recs, _ = _load_jsonl_and_metadata(root, "quantum_circuits", "circuits.jsonl", QuantumCircuitBenchmarkRecord, qc_errs)
    qc_recs_by_id: dict[str, QuantumCircuitBenchmarkRecord] = {}
    seen_qc_sigs: set[str] = set()
    qc_sim_ok = 0
    for r in qc_recs:
        if r.record_id in qc_recs_by_id:
            qc_errs.append(f"Duplicate circuit record_id '{r.record_id}'.")
        qc_recs_by_id[r.record_id] = r
        sig = f"{r.num_qubits}:{r.circuit.model_dump_json()}"
        if sig in seen_qc_sigs:
            qc_errs.append(f"Duplicate circuit content in '{r.record_id}'.")
        seen_qc_sigs.add(sig)
        if not r.is_synthetic or r.verification_status != "verified":
            qc_errs.append(f"Circuit '{r.record_id}' invalid synthetic/verification flags.")
        if verify_simulator:
            exp_p, _, _, _, tvd, fid, _ = run_aer_and_statevector(r.circuit, seed=r.seed, shots=r.verification_criteria.shots)
            if tvd > DEFAULT_MAX_TVD or fid < DEFAULT_MIN_FIDELITY:
                qc_errs.append(f"Circuit '{r.record_id}' failed Aer verification: tvd={tvd}, fid={fid}.")
            elif set(exp_p.keys()) != set(r.expected_probabilities.keys()):
                qc_errs.append(f"Circuit '{r.record_id}' expected_probabilities keys mismatch live Qiskit.")
            else:
                qc_sim_ok += 1
    if len(qc_recs) != EXPECTED_COUNTS["quantum_circuits"][1]:
        qc_errs.append(f"Expected 100 circuit records, found {len(qc_recs)}.")
    qc_splits, qc_groups = _check_grouped_split_leakage(qc_recs, dataset_key="quantum_circuits", errors=qc_errs)
    summaries.append(
        DatasetValidationCheckSummary(
            dataset_key="quantum_circuits",
            directory="datasets/quantum_circuits",
            expected_count=100,
            actual_count=len(qc_recs),
            simulator_verified_count=qc_sim_ok,
            split_counts=qc_splits,
            unique_split_groups=qc_groups,
            errors=qc_errs,
            passed=len(qc_errs) == 0,
        )
    )

    # 2. circuit_errors (200)
    flt_errs: list[str] = []
    flt_recs, _ = _load_jsonl_and_metadata(root, "circuit_errors", "fault_cases.jsonl", FaultInjectedCircuitRecord, flt_errs)
    seen_flt_ids: set[str] = set()
    seen_flt_sigs: set[str] = set()
    flt_sim_ok = 0
    for r in flt_recs:
        if r.case_id in seen_flt_ids:
            flt_errs.append(f"Duplicate fault case_id '{r.case_id}'.")
        seen_flt_ids.add(r.case_id)
        sig = f"{r.source_circuit_id}:{r.fault_category}:{r.faulty_circuit.model_dump_json()}"
        if sig in seen_flt_sigs:
            flt_errs.append(f"Duplicate fault content in '{r.case_id}'.")
        seen_flt_sigs.add(sig)
        src_rec = qc_recs_by_id.get(r.source_circuit_id)
        if src_rec is None:
            flt_errs.append(f"Fault '{r.case_id}' references unknown source_circuit_id '{r.source_circuit_id}'.")
        else:
            if src_rec.partition != r.partition or src_rec.split_group_id != r.split_group_id:
                flt_errs.append(
                    f"Cross-dataset split leakage on '{r.case_id}': source '{r.source_circuit_id}' has "
                    f"({src_rec.split_group_id}, {src_rec.partition}) != ({r.split_group_id}, {r.partition})."
                )
        if r.behavioral_fault_confirmed and r.behavior_preserving:
            flt_errs.append(f"Fault '{r.case_id}' cannot be both behavioral_fault_confirmed and behavior_preserving.")
        if r.behavioral_fault_confirmed and r.verification_result != "confirmed_behavioral_fault":
            flt_errs.append(f"Fault '{r.case_id}' inconsistent verification_result '{r.verification_result}'.")
        if verify_simulator:
            _, confirmed = _evaluate_behavioral_divergence(r.original_circuit, r.faulty_circuit, seed=r.seed, shots=r.execution_evidence.shots)
            if r.behavioral_fault_confirmed and not confirmed:
                flt_errs.append(f"Fault '{r.case_id}' is behavior-preserving on live Qiskit/Aer yet labeled behavioral fault!")
            else:
                flt_sim_ok += 1
    if len(flt_recs) != EXPECTED_COUNTS["circuit_errors"][1]:
        flt_errs.append(f"Expected 200 fault records, found {len(flt_recs)}.")
    flt_splits, flt_groups = _check_grouped_split_leakage(flt_recs, dataset_key="circuit_errors", errors=flt_errs)
    summaries.append(
        DatasetValidationCheckSummary(
            dataset_key="circuit_errors",
            directory="datasets/circuit_errors",
            expected_count=200,
            actual_count=len(flt_recs),
            simulator_verified_count=flt_sim_ok,
            split_counts=flt_splits,
            unique_split_groups=flt_groups,
            errors=flt_errs,
            passed=len(flt_errs) == 0,
        )
    )

    # 3. optimization (100)
    opt_errs: list[str] = []
    opt_recs, _ = _load_jsonl_and_metadata(root, "optimization", "benchmark_cases.jsonl", OptimizationBenchmarkRecord, opt_errs)
    seen_opt_ids: set[str] = set()
    opt_sim_ok = 0
    for r in opt_recs:
        if r.case_id in seen_opt_ids:
            opt_errs.append(f"Duplicate optimization case_id '{r.case_id}'.")
        seen_opt_ids.add(r.case_id)
        if r.optimization_successful and not r.equivalence_preserved:
            opt_errs.append(f"Optimization '{r.case_id}' claims optimization_successful=True despite equivalence_preserved=False.")
        if verify_simulator:
            equiv = bool(
                Operator(circuit_without_measurements(r.original_circuit)).equiv(
                    Operator(circuit_without_measurements(r.optimized_circuit)), rtol=1e-5, atol=1e-6
                )
            )
            if equiv != r.equivalence_preserved:
                opt_errs.append(f"Optimization '{r.case_id}' equivalence_preserved={r.equivalence_preserved} != live Operator.equiv={equiv}.")
            else:
                opt_sim_ok += 1
    if len(opt_recs) != EXPECTED_COUNTS["optimization"][1]:
        opt_errs.append(f"Expected 100 optimization records, found {len(opt_recs)}.")
    opt_splits, opt_groups = _check_grouped_split_leakage(opt_recs, dataset_key="optimization", errors=opt_errs)
    summaries.append(
        DatasetValidationCheckSummary(
            dataset_key="optimization",
            directory="datasets/optimization",
            expected_count=100,
            actual_count=len(opt_recs),
            simulator_verified_count=opt_sim_ok,
            split_counts=opt_splits,
            unique_split_groups=opt_groups,
            errors=opt_errs,
            passed=len(opt_errs) == 0,
        )
    )

    # 4. misconceptions (100)
    mis_errs: list[str] = []
    mis_recs, _ = _load_jsonl_and_metadata(root, "misconceptions", "labeled_cases.jsonl", SyntheticMisconceptionRecord, mis_errs)
    seen_mis_ids: set[str] = set()
    seen_mis_texts: set[str] = set()
    mis_sim_ok = 0
    for r in mis_recs:
        if r.case_id in seen_mis_ids:
            mis_errs.append(f"Duplicate misconception case_id '{r.case_id}'.")
        seen_mis_ids.add(r.case_id)
        norm_txt = r.synthetic_example_text.strip().lower()
        if norm_txt in seen_mis_texts:
            mis_errs.append(f"Duplicate misconception text in '{r.case_id}'.")
        seen_mis_texts.add(norm_txt)
        if r.ground_truth_label != r.misconception_category:
            mis_errs.append(f"Misconception '{r.case_id}' ground_truth_label != misconception_category.")
        if r.optional_circuit is not None and verify_simulator:
            run_aer_and_statevector(r.optional_circuit, seed=r.seed, shots=128)
            mis_sim_ok += 1
    if len(mis_recs) != EXPECTED_COUNTS["misconceptions"][1]:
        mis_errs.append(f"Expected 100 misconception records, found {len(mis_recs)}.")
    mis_splits, mis_groups = _check_grouped_split_leakage(mis_recs, dataset_key="misconceptions", errors=mis_errs)
    summaries.append(
        DatasetValidationCheckSummary(
            dataset_key="misconceptions",
            directory="datasets/misconceptions",
            expected_count=100,
            actual_count=len(mis_recs),
            simulator_verified_count=mis_sim_ok,
            split_counts=mis_splits,
            unique_split_groups=mis_groups,
            errors=mis_errs,
            passed=len(mis_errs) == 0,
        )
    )

    # 5. learning_assessments (100)
    qla_errs: list[str] = []
    qla_recs, _ = _load_jsonl_and_metadata(root, "learning_assessments", "questions.jsonl", LearningAssessmentQuestionRecord, qla_errs)
    seen_qla_ids: set[str] = set()
    seen_qla_texts: set[str] = set()
    qla_sim_ok = 0
    for r in qla_recs:
        if r.question_id in seen_qla_ids:
            qla_errs.append(f"Duplicate question_id '{r.question_id}'.")
        seen_qla_ids.add(r.question_id)
        norm_q = r.question_text.strip().lower()
        if norm_q in seen_qla_texts:
            qla_errs.append(f"Duplicate question_text in '{r.question_id}'.")
        if norm_q in EXISTING_CURATED_PROMPTS:
            qla_errs.append(f"Question '{r.question_id}' duplicates an existing QORA challenge/lesson prompt.")
        seen_qla_texts.add(norm_q)
        if not (0 <= r.correct_option_index < len(r.options)) or r.options[r.correct_option_index] != r.correct_answer:
            qla_errs.append(f"Question '{r.question_id}' correct_answer does not match options[correct_option_index].")
        if len(r.hint_sequence) < 2:
            qla_errs.append(f"Question '{r.question_id}' needs progressive hints.")
        if r.verification_circuit is not None and verify_simulator:
            run_aer_and_statevector(r.verification_circuit, seed=r.seed, shots=128)
            qla_sim_ok += 1
    if len(qla_recs) != EXPECTED_COUNTS["learning_assessments"][1]:
        qla_errs.append(f"Expected 100 assessment records, found {len(qla_recs)}.")
    qla_splits, qla_groups = _check_grouped_split_leakage(qla_recs, dataset_key="learning_assessments", errors=qla_errs)
    summaries.append(
        DatasetValidationCheckSummary(
            dataset_key="learning_assessments",
            directory="datasets/learning_assessments",
            expected_count=100,
            actual_count=len(qla_recs),
            simulator_verified_count=qla_sim_ok,
            split_counts=qla_splits,
            unique_split_groups=qla_groups,
            errors=qla_errs,
            passed=len(qla_errs) == 0,
        )
    )

    if not (root / "synthetic" / "catalog.json").exists() or not (root / "synthetic" / "boundary_manifest.json").exists():
        global_errors.append("Missing datasets/synthetic/catalog.json or boundary_manifest.json.")
    if not (root / "README.md").exists():
        global_errors.append("Missing datasets/README.md.")

    all_passed = not global_errors and all(s.passed for s in summaries)
    return DatasetValidationReport(
        valid=all_passed,
        total_records=sum(s.actual_count for s in summaries),
        datasets=summaries,
        global_errors=global_errors,
    )
