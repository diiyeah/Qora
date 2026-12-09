"""Automated retention enforcement for QORA research telemetry and governance records."""

from datetime import datetime, timedelta
import uuid

from packages.schema.adaptive import (
    CohortType,
    ParticipantGovernanceStatus,
    RetentionCleanupRecord,
    RetentionCleanupRequest,
    RetentionParticipantAction,
    RetentionRunStatus,
)
from services.api.adaptive.mastery import parse_iso_timestamp, utc_now_iso
from services.api.adaptive.storage import LearnerStorage
from services.api.errors import PlatformError

RETENTION_POLICY_DAYS: dict[str, int] = {
    "standard_90d": 90,
    "course_semester_180d": 180,
}

KNOWN_RETENTION_POLICIES: frozenset[str] = frozenset(RETENTION_POLICY_DAYS.keys()) | {"withdrawn_purge"}


def _normalize_as_of(as_of: str | None) -> tuple[datetime, str]:
    """Validate and normalize the retention evaluation timestamp strictly to UTC."""
    if as_of is None:
        iso = utc_now_iso()
        return parse_iso_timestamp(iso), iso
    if not as_of.strip():
        raise PlatformError("syntax", "Retention 'as_of' timestamp cannot be empty.", status_code=422)
    try:
        dt = parse_iso_timestamp(as_of)
    except ValueError as exc:
        raise PlatformError(
            "syntax",
            f"Invalid ISO-8601 UTC timestamp for 'as_of': '{as_of}'.",
            status_code=422,
        ) from exc
    return dt, dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _format_utc(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sanitize_error(exc: Exception, *, learner_id: str | None, pseudonym_id: str) -> str:
    """Strip direct learner_id references from diagnostic error messages saved to logs."""
    msg = f"{type(exc).__name__}: {exc}"
    if learner_id:
        msg = msg.replace(learner_id, pseudonym_id)
    return msg[:300]


def evaluate_participant_retention(
    gov: ParticipantGovernanceStatus,
    *,
    as_of_dt: datetime,
) -> tuple[str, str | None, str | None, str | None]:
    """Evaluate a participant's retention state at `as_of_dt` without mutating any data.

    Returns `(status, retention_start_iso, expires_at_iso, note)` where `status` is one of:
    - `skipped_unconsented`: learner never entered a research consent lifecycle (`not_requested`)
    - `skipped_unknown_policy`: unrecognized or unsafe policy; never delete
    - `skipped_invalid_timestamp`: missing or malformed retention start date; never delete
    - `skipped_active`: within the configured retention window (`as_of_dt < expires_dt`)
    - `expired`: retention window has elapsed (`as_of_dt >= expires_dt`) or `withdrawn_purge`
    """
    if gov.consent_status == "not_requested":
        return (
            "skipped_unconsented",
            None,
            None,
            "Learner has consent_status='not_requested'; non-research/operational records are preserved.",
        )

    policy = (gov.retention_policy or "").strip()
    if policy not in KNOWN_RETENTION_POLICIES:
        return (
            "skipped_unknown_policy",
            None,
            None,
            f"Unknown retention policy '{gov.retention_policy}'; skipped safely without deletion.",
        )

    if policy == "withdrawn_purge" and gov.consent_status != "withdrawn":
        return (
            "skipped_unknown_policy",
            None,
            None,
            "Policy 'withdrawn_purge' is invalid when consent_status is not 'withdrawn'; skipped safely.",
        )

    if gov.consent_status == "withdrawn" and policy == "withdrawn_purge":
        purge_start_raw: str | None = gov.withdrawn_at or gov.consent_timestamp or gov.updated_at
        if not purge_start_raw or not purge_start_raw.strip():
            return (
                "skipped_invalid_timestamp",
                None,
                None,
                "Missing withdrawal timestamp for withdrawn_purge; skipped safely.",
            )
        try:
            start_dt = parse_iso_timestamp(purge_start_raw)
        except ValueError:
            return (
                "skipped_invalid_timestamp",
                None,
                None,
                "Unparseable withdrawal timestamp; skipped safely.",
            )
        start_iso = _format_utc(start_dt)
        return (
            "expired",
            start_iso,
            start_iso,
            "Participant withdrew with purge telemetry requested.",
        )

    days = RETENTION_POLICY_DAYS[policy]
    start_raw: str | None = (
        gov.consent_timestamp or gov.withdrawn_at
        if gov.consent_status == "withdrawn"
        else gov.consent_timestamp
    )
    if not start_raw or not start_raw.strip():
        return (
            "skipped_invalid_timestamp",
            None,
            None,
            "Missing consent_timestamp retention start date; skipped safely.",
        )
    try:
        start_dt = parse_iso_timestamp(start_raw)
    except ValueError:
        return (
            "skipped_invalid_timestamp",
            None,
            None,
            "Unparseable retention start timestamp; skipped safely.",
        )

    expires_dt = start_dt + timedelta(days=days)
    start_iso = _format_utc(start_dt)
    expires_iso = _format_utc(expires_dt)
    if as_of_dt >= expires_dt:
        return (
            "expired",
            start_iso,
            expires_iso,
            f"Retention period ({policy}, {days}d) elapsed as of {_format_utc(as_of_dt)}.",
        )
    return (
        "skipped_active",
        start_iso,
        expires_iso,
        f"Within retention period ({policy}, expires {expires_iso}).",
    )


def is_participant_retention_expired(
    gov: ParticipantGovernanceStatus,
    *,
    as_of_iso: str,
) -> bool:
    """Return True if participant research data is already finalized expired or elapsed at `as_of_iso`."""
    if gov.research_expired_at is not None:
        return True
    as_of_dt, _ = _normalize_as_of(as_of_iso)
    decision, _, _, _ = evaluate_participant_retention(gov, as_of_dt=as_of_dt)
    return decision == "expired"


def run_retention_cleanup(
    storage: LearnerStorage,
    request: RetentionCleanupRequest | None = None,
) -> RetentionCleanupRecord:
    """Enforce research telemetry retention policies in dry-run or execution mode with full auditability.

    Strict protections:
    - Never deletes identity/authentication rows (`users`, `learners`, `learning_sessions`, `role_invites`).
    - Never deletes operational learning progress/history (`attempt_logs`, `concept_mastery`,
      `lesson_progress`, `hint_usage_logs`, `misconceptions`, `recommendation_logs`, `workspaces`).
    - Never overwrites consent/withdrawal history (`consent_status`, `consent_timestamp`, `withdrawn_at`).
    - Never treats unknown/invalid retention policies or missing timestamps as eligible for deletion.
    - Deletes expired `development_ai_events` and `ai_interactions` telemetry per participant in
      isolated transactions so partial failures preserve unrelated records and allow clean retries.
    """
    req = request or RetentionCleanupRequest()
    as_of_dt, as_of_iso = _normalize_as_of(req.as_of)
    executed_at = utc_now_iso()
    cleanup_id = f"ret_{uuid.uuid4().hex[:12]}"

    allowed_cohorts: set[CohortType] | None = set(req.cohort_types) if req.cohort_types else None
    gov_list = sorted(storage.list_participant_governance(), key=lambda g: (g.pseudonym_id, g.learner_id))

    deleted_by_table: dict[str, int] = {
        "development_ai_events": 0,
        "ai_interactions": 0,
    }
    if req.include_imported_datasets:
        deleted_by_table["imported_research_datasets"] = 0

    affected_pseudonyms: list[str] = []
    affected_participants = 0
    affected_records = 0
    skipped_unknown_policy = 0
    failed_count = 0
    warnings: list[str] = []
    errors: list[str] = []
    actions: list[RetentionParticipantAction] = []
    applied_policies: set[str] = set()

    for gov in gov_list:
        if allowed_cohorts is not None and gov.cohort_type not in allowed_cohorts:
            continue

        decision, start_iso, expires_iso, note = evaluate_participant_retention(gov, as_of_dt=as_of_dt)

        if decision == "skipped_unconsented":
            actions.append(
                RetentionParticipantAction(
                    pseudonym_id=gov.pseudonym_id,
                    cohort_type=gov.cohort_type,
                    consent_status=gov.consent_status,
                    retention_policy=gov.retention_policy,
                    retention_start_at=start_iso,
                    expires_at=expires_iso,
                    action="skipped_unconsented",
                    note=note,
                )
            )
            continue

        if decision == "skipped_unknown_policy":
            skipped_unknown_policy += 1
            warn = f"Participant {gov.pseudonym_id}: {note}"
            warnings.append(warn)
            actions.append(
                RetentionParticipantAction(
                    pseudonym_id=gov.pseudonym_id,
                    cohort_type=gov.cohort_type,
                    consent_status=gov.consent_status,
                    retention_policy=gov.retention_policy,
                    retention_start_at=start_iso,
                    expires_at=expires_iso,
                    action="skipped_unknown_policy",
                    note=note,
                )
            )
            continue

        if decision == "skipped_invalid_timestamp":
            warn = f"Participant {gov.pseudonym_id}: {note}"
            warnings.append(warn)
            actions.append(
                RetentionParticipantAction(
                    pseudonym_id=gov.pseudonym_id,
                    cohort_type=gov.cohort_type,
                    consent_status=gov.consent_status,
                    retention_policy=gov.retention_policy,
                    retention_start_at=start_iso,
                    expires_at=expires_iso,
                    action="skipped_invalid_timestamp",
                    note=note,
                )
            )
            continue

        applied_policies.add(gov.retention_policy)

        if decision == "skipped_active":
            actions.append(
                RetentionParticipantAction(
                    pseudonym_id=gov.pseudonym_id,
                    cohort_type=gov.cohort_type,
                    consent_status=gov.consent_status,
                    retention_policy=gov.retention_policy,
                    retention_start_at=start_iso,
                    expires_at=expires_iso,
                    action="skipped_active",
                    note=note,
                )
            )
            continue

        # Participant retention has expired (or withdrawn_purge applies).
        try:
            eligible_counts = storage.count_expired_participant_research_records(
                gov.learner_id,
                as_of_iso=as_of_iso,
            )
            total_eligible = sum(eligible_counts.values())

            if gov.research_expired_at is not None and total_eligible == 0:
                actions.append(
                    RetentionParticipantAction(
                        pseudonym_id=gov.pseudonym_id,
                        cohort_type=gov.cohort_type,
                        consent_status=gov.consent_status,
                        retention_policy=gov.retention_policy,
                        retention_start_at=start_iso,
                        expires_at=expires_iso,
                        action="already_finalized",
                        deleted_counts_by_table=eligible_counts,
                        note=f"Already finalized at {gov.research_expired_at}; zero remaining expired telemetry rows.",
                    )
                )
                continue

            if req.dry_run:
                for tbl, cnt in eligible_counts.items():
                    deleted_by_table[tbl] = deleted_by_table.get(tbl, 0) + cnt
                affected_participants += 1
                affected_records += total_eligible
                affected_pseudonyms.append(gov.pseudonym_id)
                actions.append(
                    RetentionParticipantAction(
                        pseudonym_id=gov.pseudonym_id,
                        cohort_type=gov.cohort_type,
                        consent_status=gov.consent_status,
                        retention_policy=gov.retention_policy,
                        retention_start_at=start_iso,
                        expires_at=expires_iso,
                        action="eligible_dry_run",
                        deleted_counts_by_table=eligible_counts,
                        note=note,
                    )
                )
            else:
                purged_counts = storage.purge_expired_participant_research_data(
                    gov.learner_id,
                    as_of_iso=as_of_iso,
                )
                total_purged = sum(purged_counts.values())
                for tbl, cnt in purged_counts.items():
                    deleted_by_table[tbl] = deleted_by_table.get(tbl, 0) + cnt
                affected_participants += 1
                affected_records += total_purged
                affected_pseudonyms.append(gov.pseudonym_id)
                actions.append(
                    RetentionParticipantAction(
                        pseudonym_id=gov.pseudonym_id,
                        cohort_type=gov.cohort_type,
                        consent_status=gov.consent_status,
                        retention_policy=gov.retention_policy,
                        retention_start_at=start_iso,
                        expires_at=expires_iso,
                        action="purged",
                        deleted_counts_by_table=purged_counts,
                        note=note,
                    )
                )
        except Exception as exc:
            failed_count += 1
            err = f"Participant {gov.pseudonym_id}: {_sanitize_error(exc, learner_id=gov.learner_id, pseudonym_id=gov.pseudonym_id)}"
            errors.append(err)
            actions.append(
                RetentionParticipantAction(
                    pseudonym_id=gov.pseudonym_id,
                    cohort_type=gov.cohort_type,
                    consent_status=gov.consent_status,
                    retention_policy=gov.retention_policy,
                    retention_start_at=start_iso,
                    expires_at=expires_iso,
                    action="failed",
                    note=err,
                )
            )

    if req.include_imported_datasets:
        cutoff_iso = _format_utc(as_of_dt - timedelta(days=req.imported_retention_days))
        expired_datasets = storage.list_expired_imported_datasets(cutoff_iso=cutoff_iso)
        for ds in expired_datasets:
            ds_id = str(ds["dataset_id"])
            rec_count = int(ds["record_count"])
            if req.dry_run:
                deleted_by_table["imported_research_datasets"] = deleted_by_table.get("imported_research_datasets", 0) + 1
                affected_records += rec_count
            else:
                try:
                    purged = storage.purge_imported_research_dataset(ds_id)
                    if purged > 0:
                        deleted_by_table["imported_research_datasets"] = (
                            deleted_by_table.get("imported_research_datasets", 0) + 1
                        )
                        affected_records += purged
                except Exception as exc:
                    failed_count += 1
                    errors.append(f"Imported dataset {ds_id}: {_sanitize_error(exc, learner_id=None, pseudonym_id=ds_id)}")

    if failed_count == 0:
        status: RetentionRunStatus = "success"
    elif affected_participants > 0 or len(actions) > failed_count:
        status = "partial_failure"
    else:
        status = "failed"

    policy_applied = (
        ",".join(sorted(applied_policies))
        if applied_policies
        else "standard_90d,course_semester_180d"
    )
    if req.include_imported_datasets:
        policy_applied = f"{policy_applied};imported_{req.imported_retention_days}d"

    record = RetentionCleanupRecord(
        cleanup_id=cleanup_id,
        executed_at=executed_at,
        as_of_timestamp=as_of_iso,
        policy_applied=policy_applied,
        dry_run=req.dry_run,
        status=status,
        affected_participants=affected_participants,
        affected_records=affected_records,
        skipped_unknown_policy=skipped_unknown_policy,
        deleted_counts_by_table=deleted_by_table,
        affected_pseudonyms=affected_pseudonyms,
        participant_actions=actions,
        warnings=warnings,
        errors=errors,
    )
    storage.save_retention_cleanup_log(record)
    return record
