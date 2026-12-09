"""Strict Pydantic contracts for the 5 synthetic QORA quantum research datasets and validation reports."""

from typing import Annotated, Any, Literal

from pydantic import Field

from packages.schema.models import Circuit, ContractModel

DatasetPartition = Literal["train", "validation", "test"]
AlgorithmFamily = Literal[
    "bell_state",
    "ghz_state",
    "quantum_teleportation",
    "quantum_fourier_transform",
    "deutsch_jozsa",
    "grovers_search",
    "bernstein_vazirani",
    "quantum_phase_estimation",
]
FaultCategory = Literal[
    "incorrect_gate_ordering",
    "missing_gates",
    "incorrect_measurement",
    "invalid_qubit_mapping",
    "incorrect_rotation_parameters",
    "incorrect_control_target_relationships",
    "missing_entanglement",
    "algorithm_implementation_errors",
]
OptimizationCategory = Literal[
    "redundant_gate_removal",
    "inverse_gate_cancellation",
    "rotation_merging",
    "circuit_depth_reduction",
    "cnot_reduction",
]
AssessmentDifficulty = Literal["beginner", "intermediate", "advanced"]
AssessmentQuestionType = Literal[
    "multiple_choice",
    "circuit_output_prediction",
    "gate_behavior",
    "algorithm_understanding",
    "conceptual_reasoning",
]


class GateSequenceStep(ContractModel):
    layer: int
    name: str
    qubits: list[int]
    params: list[float] = Field(default_factory=list)


class CircuitVerificationCriteria(ContractModel):
    shots: int
    seed: int
    max_tvd: float
    min_state_fidelity: float


class QuantumCircuitBenchmarkRecord(ContractModel):
    record_id: str
    algorithm: AlgorithmFamily
    title: str
    description: str
    num_qubits: int
    num_clbits: int
    circuit: Circuit
    gate_sequence: list[GateSequenceStep]
    gate_count: int
    circuit_depth: int
    cnot_count: int
    qiskit_qasm2: str
    expected_measurement_behavior: str
    expected_probabilities: dict[str, float]
    simulated_counts: dict[str, int]
    simulated_probabilities: dict[str, float]
    statevector_nonzero_support: list[str]
    verification_criteria: CircuitVerificationCriteria
    measured_tvd: float
    state_fidelity: float
    verification_status: Literal["verified", "failed"]
    verification_method: str
    seed: int
    split_group_id: str
    partition: DatasetPartition
    provenance: Literal["synthetic_qora_aer_v1"] = "synthetic_qora_aer_v1"
    is_synthetic: Literal[True] = True


class FaultExecutionEvidence(ContractModel):
    shots: int
    seed: int
    original_counts: dict[str, int]
    faulty_counts: dict[str, int]
    corrected_counts: dict[str, int]
    original_probabilities: dict[str, float]
    faulty_probabilities: dict[str, float]
    corrected_probabilities: dict[str, float]
    original_vs_faulty_tvd: float
    original_vs_corrected_tvd: float
    unitary_equivalent_original_vs_faulty: bool
    unitary_equivalent_original_vs_corrected: bool
    state_fidelity_original_vs_faulty: float | None = None
    measurement_layout_changed: bool


class FaultInjectedCircuitRecord(ContractModel):
    case_id: str
    source_circuit_id: str
    algorithm: AlgorithmFamily
    fault_category: FaultCategory
    expected_diagnosis: str
    injection_method: str
    original_circuit: Circuit
    faulty_circuit: Circuit
    corrected_circuit: Circuit
    execution_evidence: FaultExecutionEvidence
    behavioral_fault_confirmed: bool
    behavior_preserving: bool
    verification_result: Literal["confirmed_behavioral_fault", "behavior_preserving_excluded"]
    verification_method: str
    seed: int
    split_group_id: str
    partition: DatasetPartition
    provenance: Literal["synthetic_fault_injection_v1"] = "synthetic_fault_injection_v1"
    is_synthetic: Literal[True] = True


class CircuitResourceMetrics(ContractModel):
    gate_count: int
    depth: int
    cnot_count: int


class OptimizationBenchmarkRecord(ContractModel):
    case_id: str
    algorithm_family: str
    optimization_category: OptimizationCategory
    original_circuit: Circuit
    optimized_circuit: Circuit
    original_metrics: CircuitResourceMetrics
    optimized_metrics: CircuitResourceMetrics
    optimization_method: str
    optimization_status: Literal[
        "valid_optimization",
        "no_reduction_applicable",
        "rejected_behavior_changing",
    ]
    optimization_successful: bool
    equivalence_preserved: bool
    runtime_ms: Annotated[float, Field(ge=0.0)]
    equivalence_verification_method: str
    equivalence_verification_result: Literal["equivalent", "non_equivalent"]
    seed: int
    split_group_id: str
    partition: DatasetPartition
    provenance: Literal["synthetic_optimization_benchmark_v1"] = "synthetic_optimization_benchmark_v1"
    is_synthetic: Literal[True] = True


class SyntheticMisconceptionRecord(ContractModel):
    case_id: str
    synthetic_example_text: str
    optional_circuit: Circuit | None = None
    task_context: str
    concept_id: str
    domain_topic: str
    misconception_category: str
    explanation_of_misconception: str
    correct_conceptual_explanation: str
    difficulty: AssessmentDifficulty
    ground_truth_label: str
    label_source: str
    provenance: Literal["synthetic_authored_misconception_v1"] = "synthetic_authored_misconception_v1"
    is_synthetic: Literal[True] = True
    synthetic_disclaimer: str
    seed: int
    split_group_id: str
    partition: DatasetPartition


class LearningAssessmentQuestionRecord(ContractModel):
    question_id: str
    question_text: str
    options: list[str]
    correct_option_index: Annotated[int, Field(ge=0, strict=True)]
    correct_answer: str
    explanation: str
    hint_sequence: list[str]
    difficulty: AssessmentDifficulty
    learning_outcome: str
    concept_id: str
    question_type: AssessmentQuestionType
    verification_circuit: Circuit | None = None
    verified_by_simulator: bool = False
    provenance: Literal["synthetic_original_assessment_bank_v1"] = "synthetic_original_assessment_bank_v1"
    is_synthetic: Literal[True] = True
    seed: int
    split_group_id: str
    partition: DatasetPartition


class DatasetSplitCounts(ContractModel):
    train: int
    validation: int
    test: int


class DatasetMetadataRecord(ContractModel):
    dataset_name: str
    dataset_version: str = "1.0.0"
    schema_version: str = "qora.research.dataset.v1"
    record_count: int
    generation_date: str
    provenance: str
    data_category: Literal["synthetic_benchmark"] = "synthetic_benchmark"
    is_synthetic: Literal[True] = True
    generation_methodology: str
    validation_methodology: str
    licensing: str
    simulator_verification_status: str
    simulator_config: dict[str, Any]
    intended_research_use: str
    limitations: list[str]
    reproducibility: dict[str, Any]
    split_methodology: str
    split_counts: DatasetSplitCounts
    unique_split_groups: int
    checksum_sha256: str


class DatasetValidationCheckSummary(ContractModel):
    dataset_key: str
    directory: str
    expected_count: int
    actual_count: int
    simulator_verified_count: int
    split_counts: DatasetSplitCounts
    unique_split_groups: int
    errors: list[str]
    passed: bool


class DatasetValidationReport(ContractModel):
    valid: bool
    total_records: int
    datasets: list[DatasetValidationCheckSummary]
    global_errors: list[str]
