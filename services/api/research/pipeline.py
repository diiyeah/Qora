"""Consent-aware, pseudonymized research dataset export, validation, and import pipeline (Stage 6)."""

from datetime import datetime
import hashlib
import json
import re
from typing import Any, Literal, cast
import uuid

from pydantic import ValidationError

from packages.schema.adaptive import (
    CohortType,
    DatasetCohortScope,
    DevelopmentEventType,
    ParticipantGovernanceStatus,
    ResearchDatasetBundle,
    ResearchDatasetImportResponse,
    ResearchDatasetInclusionAudit,
    ResearchDatasetMetadata,
    ResearchDatasetSummary,
    ResearchDatasetValidationIssue,
    ResearchDevelopmentEvent,
    ResearchExportRequest,
    ResearchImportRequest,
    ResearchLearningEvent,
)
from services.api.adaptive.curriculum import TASKS_BY_ID
from services.api.adaptive.lessons import LESSONS_BY_ID
from services.api.adaptive.mastery import parse_iso_timestamp, utc_now_iso
from services.api.adaptive.storage import LearnerStorage
from services.api.errors import PlatformError
from services.api.research.retention import is_participant_retention_expired

RESEARCH_SCHEMA_VERSION: Literal["qora.research.v1"] = "qora.research.v1"

ETHICS_AND_PRIVACY_NOTICE = (
    "Human-participant datasets require institutional ethics (IRB/REC) approval and informed "
    "participant consent prior to collection or analysis. Records from non-consenting, declined, "
    "and withdrawn participants are excluded from exports. Never represent synthetic or "
    "developer_test records as human-subject learning outcomes."
)

PSEUDONYMIZATION_LIMITATIONS_NOTE = (
    "Participants are identified by salted HMAC-SHA256 pseudonymous IDs (p_...) stripped of names, "
    "emails, usernames, passwords, tokens, and free-text prompts. Pseudonymization is NOT full "
    "anonymization: event timestamps are reduced to UTC calendar-day precision and event IDs are "
    "reissued for each export, but rare behavioral trajectories and stable participant IDs could still "
    "enable re-identification or cross-dataset linkage. Exported files remain access-controlled."
)

FORBIDDEN_PII_AND_SECRET_KEYS = frozenset(
    {
        "email",
        "username",
        "display_name",
        "full_name",
        "name",
        "password",
        "password_hash",
        "token",
        "access_token",
        "refresh_token",
        "session_id",
        "secret",
        "api_key",
        "invite_code",
        "code_hash",
        "learner_id",
        "user_id",
        "learning_goal",
        "prompt_summary",
        "question",
        "code",
        "school_id",
        "student_id",
        "student_number",
        "class_id",
        "classroom",
        "date_of_birth",
        "birth_date",
        "phone",
        "address",
        "ip_address",
        "device_id",
    }
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SECRET_VALUE_RE = re.compile(
    r"(pbkdf2_sha256\$|Bearer\s+[A-Za-z0-9._-]+|sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,})"
)
_PSEUDONYM_RE = re.compile(r"^p_[a-f0-9]{16}$")


def compute_dataset_checksum(
    learning_events: list[ResearchLearningEvent],
    development_events: list[ResearchDevelopmentEvent],
) -> str:
    """Compute a canonical SHA-256 digest over exported learning and development events."""
    payload = {
        "learning_events": [e.model_dump(mode="json") for e in learning_events],
        "development_events": [e.model_dump(mode="json") for e in development_events],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _scan_for_pii_or_secrets(
    value: Any,
    *,
    path: str = "",
    issues: list[ResearchDatasetValidationIssue],
) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            key_lower = str(k).lower()
            child_path = f"{path}.{k}" if path else str(k)
            if key_lower in FORBIDDEN_PII_AND_SECRET_KEYS:
                issues.append(
                    ResearchDatasetValidationIssue(
                        severity="error",
                        code="FORBIDDEN_PII_OR_SECRET_KEY",
                        message=f"Forbidden direct identifier or credential field '{child_path}' present in research payload.",
                        record_id=path or None,
                    )
                )
            _scan_for_pii_or_secrets(v, path=child_path, issues=issues)
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _scan_for_pii_or_secrets(item, path=f"{path}[{idx}]", issues=issues)
    elif isinstance(value, str):
        if _EMAIL_RE.search(value):
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="PII_EMAIL_DETECTED",
                    message=f"Email-like string detected at '{path}'.",
                    record_id=path or None,
                )
            )
        if _SECRET_VALUE_RE.search(value):
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="CREDENTIAL_OR_SECRET_DETECTED",
                    message=f"Credential/token pattern detected at '{path}'.",
                    record_id=path or None,
                )
            )


def _is_valid_iso8601(ts: str) -> bool:
    try:
        dt: datetime = parse_iso_timestamp(ts)
        return dt.year >= 1970
    except Exception:
        return False


def _export_day_timestamp(ts: str) -> str:
    """Remove time-of-day detail while preserving event ordering across UTC dates."""
    return parse_iso_timestamp(ts).date().isoformat() + "T00:00:00Z"


def export_research_dataset(
    storage: LearnerStorage,
    request: ResearchExportRequest,
    *,
    exported_at: str | None = None,
) -> ResearchDatasetBundle:
    """Export consent-screened, pseudonymized learning and development research records."""
    if not request.cohort_types:
        raise PlatformError("syntax", "Specify at least one cohort_type to export.", status_code=422)

    allowed_cohorts = set(request.cohort_types)
    effective_exported_at = exported_at or utc_now_iso()
    gov_list = storage.list_participant_governance()

    included_gov: dict[str, ParticipantGovernanceStatus] = {}
    excl_non_consent = 0
    excl_declined = 0
    excl_withdrawn = 0
    excl_cohort = 0
    excl_expired = 0

    for gov in gov_list:
        if gov.cohort_type not in allowed_cohorts:
            excl_cohort += 1
            continue
        if gov.consent_status == "withdrawn" or gov.withdrawn_at is not None:
            excl_withdrawn += 1
            continue
        if gov.consent_status == "declined":
            excl_declined += 1
            continue
        if is_participant_retention_expired(gov, as_of_iso=effective_exported_at):
            excl_expired += 1
            continue
        if request.require_consent and (
            gov.consent_status != "granted" or not gov.evaluation_participation
        ):
            excl_non_consent += 1
            continue
        included_gov[gov.learner_id] = gov

    learning_events: list[ResearchLearningEvent] = []
    for lid in sorted(included_gov):
        gov = included_gov[lid]
        attempts = storage.get_attempts(lid, limit=10_000)
        task_attempt_counts: dict[str, int] = {}
        for att in attempts:
            task_attempt_counts[att.task_id] = task_attempt_counts.get(att.task_id, 0) + 1
            task_spec = TASKS_BY_ID.get(att.task_id)
            diff = task_spec.summary.difficulty if task_spec is not None else 2
            mis_cat = att.misconceptions[0].misconception_code if att.misconceptions else None
            learning_events.append(
                ResearchLearningEvent(
                    event_id=f"le_{uuid.uuid4().hex}",
                    participant_id=gov.pseudonym_id,
                    cohort_type=gov.cohort_type,
                    study_condition=gov.study_condition,
                    event_phase=att.assessment_phase,
                    lesson_id=None,
                    concept_id=att.primary_concept_id,
                    task_id=att.task_id,
                    difficulty=diff,
                    attempt_number=task_attempt_counts[att.task_id],
                    correct=att.passed,
                    score=att.score,
                    hints_used=att.hints_used,
                    time_taken_seconds=att.duration_seconds,
                    submission_type=att.submission_type,
                    mastery_before=att.mastery_before.get(att.primary_concept_id),
                    mastery_after=att.mastery_after.get(att.primary_concept_id),
                    misconception_category=mis_cat,
                    diagnosis_status=att.diagnosis_status,
                    timestamp=_export_day_timestamp(att.submitted_at),
                )
            )

        if request.include_lesson_quizzes:
            lesson_prog = storage.get_lesson_progress_map(lid)
            for lesson_id, prog in sorted(lesson_prog.items()):
                if prog.quiz_score is None:
                    continue
                lesson_spec = LESSONS_BY_ID.get(lesson_id)
                diff = 1 if (lesson_spec is None or lesson_spec.difficulty_tier == "beginner") else (
                    2 if lesson_spec.difficulty_tier == "intermediate" else 3
                )
                learning_events.append(
                    ResearchLearningEvent(
                        event_id=f"lq_{uuid.uuid4().hex}",
                        participant_id=gov.pseudonym_id,
                        cohort_type=gov.cohort_type,
                        study_condition=gov.study_condition,
                        event_phase="lesson_quiz",
                        lesson_id=lesson_id,
                        concept_id=prog.concept_id,
                        task_id=lesson_id,
                        difficulty=diff,
                        attempt_number=1,
                        correct=prog.quiz_score >= 0.7,
                        score=prog.quiz_score,
                        hints_used=0,
                        time_taken_seconds=None,
                        submission_type="lesson_quiz",
                        mastery_before=None,
                        mastery_after=None,
                        misconception_category=None,
                        diagnosis_status="passed" if prog.quiz_score >= 0.7 else "insufficient_evidence",
                        timestamp=_export_day_timestamp(prog.updated_at or utc_now_iso()),
                    )
                )

    raw_dev = storage.list_development_ai_events()
    dev_events: list[ResearchDevelopmentEvent] = []
    for row in raw_dev:
        row_lid = cast(str | None, row.get("learner_id"))
        if row_lid is None:
            if not request.include_unattributed_dev_events or "developer_test" not in allowed_cohorts:
                continue
            cohort: CohortType = "developer_test"
            pid: str | None = None
        else:
            if row_lid not in included_gov:
                continue
            gov = included_gov[row_lid]
            cohort = gov.cohort_type
            pid = gov.pseudonym_id

        diag_corr_raw = row.get("diagnosis_correct")
        circ_eq_raw = row.get("circuit_equivalent")
        task_corr_raw = row.get("task_correct")
        ver_raw = row.get("verified")
        dev_events.append(
            ResearchDevelopmentEvent(
                event_id=f"de_{uuid.uuid4().hex}",
                participant_id=pid,
                cohort_type=cohort,
                event_type=cast(DevelopmentEventType, str(row["event_type"])),
                task_id=cast(str | None, row.get("task_id")),
                circuit_id=cast(str | None, row.get("circuit_id")),
                ai_diagnosis_category=cast(str | None, row.get("ai_diagnosis_category")),
                diagnosis_ground_truth=cast(str | None, row.get("diagnosis_ground_truth")),
                diagnosis_correct=bool(diag_corr_raw) if diag_corr_raw is not None else None,
                repair_strategy=cast(Any, row.get("repair_strategy")),
                repair_status=cast(str | None, row.get("repair_status")),
                circuit_equivalent=bool(circ_eq_raw) if circ_eq_raw is not None else None,
                task_correct=bool(task_corr_raw) if task_corr_raw is not None else None,
                verified=bool(ver_raw) if ver_raw is not None else None,
                repair_iterations=cast(int | None, row.get("repair_iterations")),
                gate_count_before=cast(int | None, row.get("gate_count_before")),
                gate_count_after=cast(int | None, row.get("gate_count_after")),
                depth_before=cast(int | None, row.get("depth_before")),
                depth_after=cast(int | None, row.get("depth_after")),
                cnot_count_before=cast(int | None, row.get("cnot_count_before")),
                cnot_count_after=cast(int | None, row.get("cnot_count_after")),
                state_fidelity=cast(float | None, row.get("state_fidelity")),
                measurement_tvd=cast(float | None, row.get("measurement_tvd")),
                execution_outcome=cast(Any, str(row.get("execution_outcome") or "success")),
                runtime_ms=cast(float | None, row.get("runtime_ms")),
                timestamp=_export_day_timestamp(str(row["created_at"])),
            )
        )

    learning_events.sort(key=lambda e: (e.timestamp, e.event_id))
    dev_events.sort(key=lambda e: (e.timestamp, e.event_id))

    observed_cohorts = {e.cohort_type for e in learning_events} | {e.cohort_type for e in dev_events}
    if len(observed_cohorts) > 1 or len(request.cohort_types) > 1 and not observed_cohorts:
        cohort_scope: DatasetCohortScope = "mixed" if len(observed_cohorts) != 1 else next(iter(observed_cohorts))
    elif len(observed_cohorts) == 1:
        cohort_scope = next(iter(observed_cohorts))
    else:
        cohort_scope = request.cohort_types[0]

    checksum = compute_dataset_checksum(learning_events, dev_events)
    meta = ResearchDatasetMetadata(
        dataset_id=f"ds_{uuid.uuid4().hex[:12]}",
        dataset_version=request.dataset_version,
        schema_version=RESEARCH_SCHEMA_VERSION,
        cohort_type=cohort_scope,
        exported_at=effective_exported_at,
        source_system="qora-api",
        checksum_sha256=checksum,
        learning_event_count=len(learning_events),
        development_event_count=len(dev_events),
        inclusion_audit=ResearchDatasetInclusionAudit(
            consented_only=request.require_consent,
            allowed_cohorts=list(request.cohort_types),
            participants_included=len(included_gov),
            excluded_non_consenting=excl_non_consent,
            excluded_declined=excl_declined,
            excluded_withdrawn=excl_withdrawn,
            excluded_cohort_mismatch=excl_cohort,
            excluded_expired=excl_expired,
        ),
        ethics_and_privacy_notice=ETHICS_AND_PRIVACY_NOTICE,
        pseudonymization_limitations=PSEUDONYMIZATION_LIMITATIONS_NOTE,
    )
    bundle = ResearchDatasetBundle(
        metadata=meta,
        learning_events=learning_events,
        development_events=dev_events,
    )
    privacy_issues: list[ResearchDatasetValidationIssue] = []
    _scan_for_pii_or_secrets(bundle.model_dump(mode="json"), issues=privacy_issues)
    if privacy_issues:
        raise PlatformError(
            "syntax",
            "Export aborted by privacy guard: potential identifier or credential detected.",
            status_code=500,
            details={"issues": [i.model_dump(mode="json") for i in privacy_issues]},
        )
    return bundle


def validate_research_dataset_bundle(
    raw_bundle: dict[str, Any],
    *,
    verify_checksum: bool = True,
    allow_mixed_cohorts: bool = False,
) -> tuple[ResearchDatasetBundle | None, list[ResearchDatasetValidationIssue]]:
    """Validate schema version, provenance, PII exclusion, duplicates, checksums, and internal consistency."""
    issues: list[ResearchDatasetValidationIssue] = []

    if not isinstance(raw_bundle, dict):
        issues.append(
            ResearchDatasetValidationIssue(
                severity="error",
                code="INVALID_BUNDLE_TYPE",
                message="Dataset payload must be a JSON object.",
            )
        )
        return None, issues

    _scan_for_pii_or_secrets(raw_bundle, issues=issues)

    meta_raw = raw_bundle.get("metadata")
    if not isinstance(meta_raw, dict):
        issues.append(
            ResearchDatasetValidationIssue(
                severity="error",
                code="MISSING_METADATA",
                message="Dataset bundle is missing required 'metadata' object.",
            )
        )
        return None, issues

    if meta_raw.get("schema_version") != RESEARCH_SCHEMA_VERSION:
        issues.append(
            ResearchDatasetValidationIssue(
                severity="error",
                code="UNSUPPORTED_SCHEMA_VERSION",
                message=(
                    f"Unsupported schema_version '{meta_raw.get('schema_version')}'; "
                    f"expected '{RESEARCH_SCHEMA_VERSION}'."
                ),
            )
        )

    try:
        bundle = ResearchDatasetBundle.model_validate(raw_bundle)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(p) for p in err.get("loc", []))
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="SCHEMA_VALIDATION_ERROR",
                    message=f"{loc}: {err.get('msg')}",
                    record_id=loc or None,
                )
            )
        return None, issues

    meta = bundle.metadata
    if not _is_valid_iso8601(meta.exported_at):
        issues.append(
            ResearchDatasetValidationIssue(
                severity="error",
                code="INVALID_TIMESTAMP",
                message=f"Invalid exported_at ISO-8601 timestamp: '{meta.exported_at}'.",
            )
        )

    if meta.learning_event_count != len(bundle.learning_events):
        issues.append(
            ResearchDatasetValidationIssue(
                severity="error",
                code="COUNT_MISMATCH",
                message=(
                    f"metadata.learning_event_count={meta.learning_event_count} does not match "
                    f"len(learning_events)={len(bundle.learning_events)}."
                ),
            )
        )
    if meta.development_event_count != len(bundle.development_events):
        issues.append(
            ResearchDatasetValidationIssue(
                severity="error",
                code="COUNT_MISMATCH",
                message=(
                    f"metadata.development_event_count={meta.development_event_count} does not match "
                    f"len(development_events)={len(bundle.development_events)}."
                ),
            )
        )

    expected_checksum = compute_dataset_checksum(bundle.learning_events, bundle.development_events)
    if verify_checksum and meta.checksum_sha256 != expected_checksum:
        issues.append(
            ResearchDatasetValidationIssue(
                severity="error",
                code="CHECKSUM_MISMATCH",
                message="Dataset SHA-256 checksum does not match event records.",
            )
        )

    seen_learning_ids: set[str] = set()
    event_cohorts: set[CohortType] = set()
    for le in bundle.learning_events:
        if le.event_id in seen_learning_ids:
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="DUPLICATE_EVENT_ID",
                    message=f"Duplicate learning event_id '{le.event_id}'.",
                    record_id=le.event_id,
                )
            )
        seen_learning_ids.add(le.event_id)
        event_cohorts.add(le.cohort_type)
        if not _PSEUDONYM_RE.match(le.participant_id):
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="INVALID_PSEUDONYM_ID",
                    message=(
                        f"participant_id '{le.participant_id}' must use salted pseudonymous format 'p_<16 hex>'."
                    ),
                    record_id=le.event_id,
                )
            )
        if not _is_valid_iso8601(le.timestamp):
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="INVALID_TIMESTAMP",
                    message=f"Malformed event timestamp '{le.timestamp}'.",
                    record_id=le.event_id,
                )
            )
        if le.correct and le.score == 0.0:
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="INCONSISTENT_RECORD",
                    message=f"Learning event '{le.event_id}' marks correct=true with score=0.0.",
                    record_id=le.event_id,
                )
            )

    seen_dev_ids: set[str] = set()
    for de in bundle.development_events:
        if de.event_id in seen_dev_ids:
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="DUPLICATE_EVENT_ID",
                    message=f"Duplicate development event_id '{de.event_id}'.",
                    record_id=de.event_id,
                )
            )
        seen_dev_ids.add(de.event_id)
        event_cohorts.add(de.cohort_type)
        if de.participant_id is not None and not _PSEUDONYM_RE.match(de.participant_id):
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="INVALID_PSEUDONYM_ID",
                    message=(
                        f"participant_id '{de.participant_id}' must use salted pseudonymous format 'p_<16 hex>'."
                    ),
                    record_id=de.event_id,
                )
            )
        if not _is_valid_iso8601(de.timestamp):
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="INVALID_TIMESTAMP",
                    message=f"Malformed development event timestamp '{de.timestamp}'.",
                    record_id=de.event_id,
                )
            )
        if de.task_correct is True and de.verified is False and de.execution_outcome in {"error", "rejected"}:
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="INCONSISTENT_RECORD",
                    message=(
                        f"Development event '{de.event_id}' claims task_correct=true despite verified=false and {de.execution_outcome}."
                    ),
                    record_id=de.event_id,
                )
            )

    if not allow_mixed_cohorts:
        if meta.cohort_type == "mixed" and len(event_cohorts) > 1:
            issues.append(
                ResearchDatasetValidationIssue(
                    severity="error",
                    code="COHORT_MIXING_ERROR",
                    message=(
                        f"Mixed cohorts detected ({sorted(event_cohorts)}); synthetic, developer_test, "
                        "and human_participant cohorts must stay separated unless allow_mixed_cohorts=true."
                    ),
                )
            )
        elif meta.cohort_type != "mixed":
            mismatched = sorted(c for c in event_cohorts if c != meta.cohort_type)
            if mismatched:
                issues.append(
                    ResearchDatasetValidationIssue(
                        severity="error",
                        code="PROVENANCE_MISMATCH",
                        message=(
                            f"Event cohort(s) {mismatched} do not match dataset metadata.cohort_type '{meta.cohort_type}'."
                        ),
                    )
                )

    has_errors = any(i.severity == "error" for i in issues)
    return (None if has_errors else bundle), issues


def import_research_dataset(
    storage: LearnerStorage,
    request: ResearchImportRequest,
) -> ResearchDatasetImportResponse:
    """Validate and persist an exported research dataset into separated research tables."""
    bundle, issues = validate_research_dataset_bundle(
        request.bundle,
        verify_checksum=request.verify_checksum,
        allow_mixed_cohorts=request.allow_mixed_cohorts,
    )
    if bundle is None:
        raise PlatformError(
            "syntax",
            "Research dataset import rejected by validation checks.",
            status_code=422,
            details={"issues": [i.model_dump(mode="json") for i in issues]},
        )
    summary = storage.save_imported_research_dataset(bundle)
    return ResearchDatasetImportResponse(valid=True, summary=summary, issues=issues)
