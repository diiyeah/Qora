# QORA Research Data Governance & Evaluation Protocol

## 1. Ethics Approval & Synthetic-vs-Human Data Policy

### Current Evidence Status

The repository currently contains **no external classroom dataset and no human-participant evaluation results**. Reported percentages and learning gains from `synthetic_benchmark` or `benchmark_datasets` runs measure behavior on generated cases only. They do not establish that QORA improves learning or tutoring outcomes in a classroom. A report must retain its cohort provenance, and synthetic results must never be presented as human evidence.

Before making a classroom-effectiveness claim, use the readiness checklist in [CLASSROOM_PILOT_READINESS.md](CLASSROOM_PILOT_READINESS.md), collect an approved and consented dataset, then evaluate it as `live_consented` or `imported_dataset`. Until then, describe results as software or synthetic-benchmark validation.

- **Institutional Ethics Requirement**: Collecting or analyzing human-subject educational or developer data in QORA requires prior institutional ethics board (IRB/REC) review, approval, and informed participant consent under the approved study protocol.
- **No Unconsented Enrollment**: New accounts and pre-existing learners default to `consent_status='not_requested'`, `evaluation_participation=False`, and `cohort_type='developer_test'`. QORA never silently enrolls existing learners into research cohorts.
- **No Synthetic/Real Substitution**: Synthetic benchmark outputs (`cohort_type='synthetic'`) and software-testing traces (`cohort_type='developer_test'`) are strictly separated from `pilot` and `human_participant` datasets. Datasets mixing cohorts are rejected on import unless `allow_mixed_cohorts=True` is requested explicitly for internal validation audits.
- **Current Repository Data Status**: No external classroom dataset or real human-subject telemetry has been collected or committed to this repository; only synthetic/code-defined benchmarks and isolated test fixtures are present.

---

## 2. Privacy, Pseudonymization & Consent Governance

### SQLite Separation (`v5_consent_and_research_telemetry`)
Participant identities and consent governance are stored in `participant_governance` and identity/auth tables (`users`, `learners`, `learning_sessions`), separately from pseudonymized research exports and `imported_research_datasets` (`imported_learning_events`, `imported_development_events`).

### Pseudonymization Approach & Limitations
- Each participant receives a salted HMAC-SHA256 pseudonymous identifier `p_<16 hex>` derived from `QORA_RESEARCH_SALT` (kept independent from `QORA_AUTH_SECRET`).
- Research exports strip direct identifiers and secrets, including school/class identifiers, contact details, account IDs, credentials, and free-text prompts/questions/raw goals. They run a recursive key + regex privacy guard before serialization and on import.
- Event timestamps in exports are reduced to UTC calendar-day precision, and event IDs are reissued for each export to avoid direct joins to operational record IDs.
- **Limitation (Pseudonymization ≠ Anonymization)**: Stable participant pseudonyms are needed for longitudinal analysis. Rare behavior sequences, task patterns, or linkage across exports may still enable re-identification. Treat every export as access-controlled sensitive data under the approved data-management plan; do not describe it as anonymous.

### Consent & Withdrawal Lifecycle
- **Status values**: `not_requested`, `granted`, `declined`, `withdrawn`.
- **Participant Control**: `PUT /v1/learners/{learner_id}/consent` is restricted to the authenticated owner (`learner_id == token.learner_id`) or an `admin`. Researchers (`POST /v1/research/participants/{learner_id}/cohort`) can tag `cohort_type` (`synthetic`, `developer_test`, `pilot`, `human_participant`) and `study_condition`, but cannot alter `consent_status`.
- **Withdrawal & Retention**: Setting `consent_status='withdrawn'` immediately excludes the participant from all subsequent exports. Supplying `purge_telemetry=true` (`--purge` in CLI) additionally deletes the participant's recorded telemetry (`development_ai_events`, `ai_interactions`, `recommendation_logs`, `hint_usage_logs`, `misconceptions`, `attempt_logs`, `lesson_progress`) while retaining an excluded governance tombstone (`consent_status='withdrawn'`, `retention_policy='withdrawn_purge'`). Automated time-based retention rules are detailed in [Section 5](#5-automated-research-data-retention-governance-v6_automated_research_retention).

---

## 3. Versioned Dataset Schema (`qora.research.v1`)

Every exported dataset bundle (`ResearchDatasetBundle`) contains:
1. **`metadata` (`ResearchDatasetMetadata`)**: `dataset_id`, `dataset_version`, `schema_version='qora.research.v1'`, `cohort_type`, `exported_at`, `source_system`, canonical `checksum_sha256`, exact `learning_event_count`, `development_event_count`, `inclusion_audit` (included/excluded counts by consent & cohort), `ethics_and_privacy_notice`, and `pseudonymization_limitations`.
2. **`learning_events` (`ResearchLearningEvent`)**: `event_id` (reissued per export), `participant_id` (`p_...`), `cohort_type`, `study_condition`, `event_phase` (`pre_test | practice | post_test | delayed_retention | lesson_quiz`), `lesson_id`, `concept_id`, `task_id`, `difficulty` (1..4), `attempt_number`, `correct`, `score`, `hints_used`, `time_taken_seconds`, `submission_type`, `mastery_before`, `mastery_after`, `misconception_category`, `diagnosis_status`, and ISO-8601 `timestamp` at UTC day precision.
3. **`development_events` (`ResearchDevelopmentEvent`)**: `event_id` (reissued per export), `participant_id`, `cohort_type`, `event_type` (`diagnosis | repair | optimization | explain | challenge_generation | simulation | sandbox_execution`), `task_id`, `circuit_id`, `ai_diagnosis_category`, `diagnosis_ground_truth`, `diagnosis_correct`, `repair_strategy`, `repair_status`, `circuit_equivalent`, `task_correct`, `verified`, `repair_iterations`, `gate_count_before/after`, `depth_before/after`, `cnot_count_before/after`, `state_fidelity`, `measurement_tvd`, `execution_outcome`, `runtime_ms`, and day-precision `timestamp`.

### Export / Validate / Import Commands

```shell
# Assign cohort metadata (without enrolling or granting consent)
python scripts/research_data.py assign-cohort --learner-id <id> --cohort pilot --condition adaptive

# Record explicit participant consent or withdrawal
python scripts/research_data.py consent --learner-id <id> --status granted --consent-version irb-2026-v1
python scripts/research_data.py consent --learner-id <id> --status withdrawn --purge

# Export consent-screened dataset
python scripts/research_data.py export --cohort human_participant --dataset-version 1.0.0 --output data/export_human.json

# Validate checksum, schema_version, provenance, duplicate events, and zero-PII invariants
python scripts/research_data.py validate --input data/export_human.json

# Import into isolated research SQLite tables
python scripts/research_data.py import --input data/export_human.json
```

---

## 4. Reproducible Experiments (Experiments 1–4)

Run via CLI (synthetic benchmark vs. imported dataset vs. consented live export):

```shell
# Synthetic benchmark (explicitly labeled is_synthetic_benchmark=True, cohort_type='synthetic')
python scripts/run_research_experiments.py --source synthetic_benchmark --seed 42 --output-json reports/stage6_syn.json --output-md reports/stage6_syn.md

# Validated imported dataset evaluation
python scripts/run_research_experiments.py --source imported_dataset --input data/export_human.json --output-json reports/human_eval.json --output-md reports/human_eval.md
```

Or via authenticated API (`instructor`, `researcher`, or `admin` role required):
- `POST /v1/research/datasets/export`
- `POST /v1/research/datasets/import`
- `GET /v1/research/datasets` & `GET /v1/research/datasets/{dataset_id}`
- `POST /v1/research/experiments`

### Experiment Metrics & Statistical Methodology

1. **Experiment 1 — Circuit-Grounded AI Diagnosis vs. Generic Ungrounded Baseline**
   - Metrics: `accuracy` (+ 95% Wilson score CI), `macro_precision`, `macro_recall`, `macro_f1`, per-category `Precision/Recall/F1/Support`, `correction_correctness_rate`, and `missing_ground_truth_excluded`.
2. **Experiment 2 — Execution-Guided Repair vs. One-Shot Unverified Repair**
   - Metrics: `repair_success_rate` (+ 95% Wilson CI), **`circuit_equivalence_rate`** (unitary equivalence to input), **`task_correctness_rate`** (satisfies target challenge hidden/visible constraints), `verification_failure_rate`, `mean_iterations`, `mean_runtime_ms`, and `simulator_evaluations`. Equivalence to a broken circuit is tracked separately from challenge correctness.
3. **Experiment 3 — Quantum Circuit Optimization**
   - Compares Original Circuit vs. Standard Deterministic Optimization (`qiskit.transpile` L1) vs. QORA Execution-Verified Optimization.
   - Metrics: `valid_optimization_rate`, `equivalence_preserved_rate`, `task_correctness_rate`, `mean_gate_reduction_pct`, `mean_depth_reduction_pct` (with Student-$t$ 95% CIs), `mean_cnot_reduction_pct`, `mean_runtime_ms`, and `rejected_behavior_changing_count`. Behavior-changing optimizations never receive gate/depth reduction credit.
4. **Experiment 4 — Adaptive Learning**
   - Metrics: `pre_test_mean`, `post_test_mean`, paired `learning_gain_mean` (+ 95% Student-$t$ CI), `mean_time_to_mastery_seconds`, `mean_attempts_per_participant`, `mean_hints_per_attempt`, `retention_mean` (+ 95% CI), `concept_mastery_delta`, and between-group Welch two-sample $t$-test (`welch_t_stat`, exact incomplete-beta two-sided `p_value_approx`) + bias-corrected `hedges_g` when paired adaptive vs. static control groups exist.
   - Missing data (`missing_pre_test_participants`, `missing_post_test_participants`, `missing_retention_participants`, `missing_time_taken_events`, `missing_mastery_delta_events`) are reported explicitly. Uncontrolled/single-arm observational cohorts set `comparative_design_supported=False` and `causal_claim_permitted=False`.

---

## 5. Automated Research Data Retention Governance (`v6_automated_research_retention`)

QORA enforces expiration schedules for research telemetry while isolating operational education and authentication records from research cleanup (`services/api/research/retention.py`, SQLite migration `v6_automated_research_retention`).

### Supported Policies & Retention Clock
- **`standard_90d`**: Expires `90` days (UTC) after `consent_timestamp` (or `consent_timestamp or withdrawn_at` if withdrawn without immediate purge).
- **`course_semester_180d`**: Expires `180` days (UTC) after `consent_timestamp`.
- **`withdrawn_purge`**: Valid only when `consent_status='withdrawn'`, marking recorded research telemetry for cleanup while retaining the excluded governance tombstone.
- **Unknown Policy / Invalid Timestamp Safety**: Unrecognized `retention_policy` values, `withdrawn_purge` on non-withdrawn rows, missing `consent_timestamp` values, and non-enrolled learners (`consent_status='not_requested'`) are **never** deleted automatically; unknown policies and invalid timestamps emit sanitized warnings and increment `skipped_unknown_policy`.

### Data Classification & Separation
| Category | Tables | Behavior on Retention Expiration |
| :--- | :--- | :--- |
| **Identity & Authentication** | `users`, `learners`, `learning_sessions`, `role_invites` | **Preserved** (never deleted by research retention) |
| **Consent & Governance** | `participant_governance` | **Consent history preserved** (`consent_status`, `consent_version`, `consent_timestamp`, `withdrawn_at` untouched); sets `research_expired_at` & disables `evaluation_participation` |
| **Operational Learning** | `attempt_logs`, `concept_mastery`, `lesson_progress`, `hint_usage_logs`, `misconceptions`, `recommendation_logs`, `workspaces` | **Preserved** for the learner; participant is excluded (`excluded_expired`) from all future `export_research_dataset` exports |
| **Research AI & Dev Telemetry** | `development_ai_events`, `ai_interactions` | **Purged** per expired participant (`created_at <= as_of`) in isolated transactions so partial failures do not corrupt unrelated records and retries recover cleanly |
| **Imported Datasets & Reports** | `imported_research_datasets`, `imported_*`, generated report artifacts | **Preserved by default**; imported bundles older than `imported_retention_days` (`180` default) purge only when `--include-imported` / `include_imported_datasets=true` is passed |
| **Retention Audit Trail** | `retention_cleanup_logs` | Records `cleanup_id`, `executed_at`, `as_of_timestamp`, `policy_applied`, `dry_run`, `status`, `affected_participants`, `affected_records`, `skipped_unknown_policy`, and sanitized `details_json` (pseudonyms and counts only; zero PII/secrets) |

### CLI & Staff-Gated API Enforcement

```shell
# Preview eligible expirations without deleting any telemetry or mutating participant_governance (default)
python scripts/research_data.py retention --dry-run

# Permanently enforce eligible research telemetry expiration and mark expired participants excluded from exports
python scripts/research_data.py retention --execute

# Optional deterministic UTC timestamp cutoff and imported-bundle cleanup
python scripts/research_data.py retention --execute --as-of 2026-12-07T00:00:00Z --include-imported --imported-days 180
```

Authenticated `instructor`, `researcher`, or `admin` staff can also trigger dry-runs, executions, and audit-log inspection via `POST /v1/research/retention/run` and `GET /v1/research/retention/logs`. Docker Compose runs retention in the separate `retention-worker` service; the FastAPI process scheduler is disabled by default. For other deployments, run `python -m scripts.retention_worker` as a standalone worker or schedule `python scripts/research_data.py retention --execute` externally after auditing `--dry-run` output. Run one scheduled worker per database.
