"""Tests for QORA's 5 synthetic quantum research datasets (600 records), validation, split leakage, and experiment integration."""

from pathlib import Path
import shutil
import zipfile

from services.api.research.dataset_schemas import (
    FaultInjectedCircuitRecord,
    LearningAssessmentQuestionRecord,
    OptimizationBenchmarkRecord,
    QuantumCircuitBenchmarkRecord,
    SyntheticMisconceptionRecord,
)
from services.api.research.dataset_validator import validate_all_research_datasets
from services.api.research.experiments import run_benchmark_datasets_evaluation


def test_all_five_datasets_present_verified_and_leakage_free() -> None:
    report = validate_all_research_datasets(root_dir="datasets", verify_simulator=True)
    assert report.valid is True
    assert report.total_records == 600
    counts = {d.dataset_key: d.actual_count for d in report.datasets}
    assert counts == {
        "quantum_circuits": 100,
        "circuit_errors": 200,
        "optimization": 100,
        "misconceptions": 100,
        "learning_assessments": 100,
    }
    for d in report.datasets:
        assert d.passed is True
        assert d.split_counts.train > 0
        assert d.split_counts.validation > 0
        assert d.split_counts.test > 0


def test_dataset_coverage_and_synthetic_provenance_invariants() -> None:
    qc_recs = [
        QuantumCircuitBenchmarkRecord.model_validate_json(ln)
        for ln in Path("datasets/quantum_circuits/circuits.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len({r.algorithm for r in qc_recs}) == 8
    assert all(r.is_synthetic and r.verification_status == "verified" for r in qc_recs)

    flt_recs = [
        FaultInjectedCircuitRecord.model_validate_json(ln)
        for ln in Path("datasets/circuit_errors/fault_cases.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len({r.fault_category for r in flt_recs}) == 8
    assert all(r.behavioral_fault_confirmed and not r.behavior_preserving for r in flt_recs)

    opt_recs = [
        OptimizationBenchmarkRecord.model_validate_json(ln)
        for ln in Path("datasets/optimization/benchmark_cases.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len({r.optimization_category for r in opt_recs}) == 5
    assert any(r.optimization_status == "rejected_behavior_changing" and not r.optimization_successful for r in opt_recs)
    assert any(r.optimization_status == "no_reduction_applicable" and not r.optimization_successful for r in opt_recs)

    mis_recs = [
        SyntheticMisconceptionRecord.model_validate_json(ln)
        for ln in Path("datasets/misconceptions/labeled_cases.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len({r.concept_id for r in mis_recs}) == 8
    assert all(r.is_synthetic and "NOT a real student" in r.synthetic_disclaimer for r in mis_recs)

    qla_recs = [
        LearningAssessmentQuestionRecord.model_validate_json(ln)
        for ln in Path("datasets/learning_assessments/questions.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    assert len({r.question_type for r in qla_recs}) == 5
    assert {r.difficulty for r in qla_recs} == {"beginner", "intermediate", "advanced"}


def test_validator_catches_equivalent_fault_leakage_and_unsafe_optimization(tmp_path: Path) -> None:
    ds_copy = tmp_path / "datasets"
    shutil.copytree("datasets", ds_copy)

    # 1. Inject a behavior-preserving mutation (faulty == original) into fault_cases.jsonl
    flt_path = ds_copy / "circuit_errors" / "fault_cases.jsonl"
    flt_lines = flt_path.read_text(encoding="utf-8").splitlines()
    first_flt = FaultInjectedCircuitRecord.model_validate_json(flt_lines[0])
    tampered_flt = first_flt.model_copy(update={"faulty_circuit": first_flt.original_circuit})
    flt_lines[0] = tampered_flt.model_dump_json()
    flt_path.write_text("\n".join(flt_lines) + "\n", encoding="utf-8")

    # 2. Inject cross-partition leakage in optimization/benchmark_cases.jsonl
    opt_path = ds_copy / "optimization" / "benchmark_cases.jsonl"
    opt_lines = opt_path.read_text(encoding="utf-8").splitlines()
    o0 = OptimizationBenchmarkRecord.model_validate_json(opt_lines[0])
    o1 = OptimizationBenchmarkRecord.model_validate_json(opt_lines[1])
    opt_lines[1] = o1.model_copy(
        update={
            "split_group_id": o0.split_group_id,
            "partition": "test" if o0.partition != "test" else "train",
        }
    ).model_dump_json()
    opt_path.write_text("\n".join(opt_lines) + "\n", encoding="utf-8")

    bad_report = validate_all_research_datasets(root_dir=ds_copy, verify_simulator=True)
    assert bad_report.valid is False
    flt_summary = next(d for d in bad_report.datasets if d.dataset_key == "circuit_errors")
    opt_summary = next(d for d in bad_report.datasets if d.dataset_key == "optimization")
    assert any("behavior-preserving" in e for e in flt_summary.errors)
    assert any("Split leakage" in e for e in opt_summary.errors)


def test_benchmark_datasets_experiment_integration_and_zip_bundle() -> None:
    report = run_benchmark_datasets_evaluation(partition="test", seed=42)
    assert report.is_synthetic_benchmark is True
    assert report.experiment_1_diagnosis.sample_size == 49
    assert report.experiment_2_repair.sample_size == 49
    assert report.experiment_3_optimization.sample_size == 20
    assert report.experiment_4_adaptive_learning.total_participants == 0
    assert report.experiment_4_adaptive_learning.comparative_design_supported is False
    assert report.experiment_4_adaptive_learning.causal_claim_permitted is False

    zip_path = Path("exports/qora_quantum_research_datasets_v1.zip")
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    for required in (
        "datasets/README.md",
        "datasets/quantum_circuits/circuits.jsonl",
        "datasets/quantum_circuits/metadata.json",
        "datasets/circuit_errors/fault_cases.jsonl",
        "datasets/circuit_errors/metadata.json",
        "datasets/optimization/benchmark_cases.jsonl",
        "datasets/optimization/metadata.json",
        "datasets/misconceptions/labeled_cases.jsonl",
        "datasets/misconceptions/metadata.json",
        "datasets/learning_assessments/questions.jsonl",
        "datasets/learning_assessments/metadata.json",
        "datasets/synthetic/catalog.json",
        "datasets/synthetic/boundary_manifest.json",
        "scripts/generate_research_datasets.py",
        "scripts/validate_research_datasets.py",
    ):
        assert required in names
