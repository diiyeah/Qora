"""CLI for Stage 6 consent governance, anonymized research dataset export, validation, and import."""

import argparse
import json
from pathlib import Path
from typing import Literal, cast

from packages.schema.adaptive import (
    CohortAssignmentRequest,
    CohortType,
    ConsentUpdateRequest,
    ResearchExportRequest,
    ResearchImportRequest,
    RetentionCleanupRequest,
    StudyCondition,
)
from services.api.adaptive.storage import LearnerStorage
from services.api.research.pipeline import (
    export_research_dataset,
    import_research_dataset,
    validate_research_dataset_bundle,
)
from services.api.research.retention import run_retention_cleanup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", default=None, help="Optional SQLite path (defaults to QORA_DB_PATH or data/qora.db)")
    sub = parser.add_subparsers(dest="command", required=True)

    exp = sub.add_parser("export", help="Export consent-screened, pseudonymized dataset JSON")
    exp.add_argument("--output", required=True, help="Destination JSON file path")
    exp.add_argument("--dataset-version", default="1.0.0")
    exp.add_argument(
        "--cohort",
        action="append",
        choices=["synthetic", "developer_test", "pilot", "human_participant"],
        default=[],
        help="Allowed cohort_type (repeatable; defaults to human_participant)",
    )
    exp.add_argument("--no-require-consent", action="store_true", help="Only for synthetic/dev audits; never mixes declined/withdrawn")
    exp.add_argument("--include-unattributed-dev", action="store_true", help="Include anonymous developer_test events")

    val = sub.add_parser("validate", help="Validate an exported dataset JSON file without importing")
    val.add_argument("--input", required=True)
    val.add_argument("--skip-checksum", action="store_true")
    val.add_argument("--allow-mixed-cohorts", action="store_true")

    imp = sub.add_parser("import", help="Validate and import a dataset JSON file into separated SQLite research tables")
    imp.add_argument("--input", required=True)
    imp.add_argument("--skip-checksum", action="store_true")
    imp.add_argument("--allow-mixed-cohorts", action="store_true")

    con = sub.add_parser("consent", help="Record explicit participant consent, refusal, or withdrawal")
    con.add_argument("--learner-id", required=True)
    con.add_argument("--status", choices=["granted", "declined", "withdrawn"], required=True)
    con.add_argument("--consent-version", default="irb-pending-v1")
    con.add_argument("--purge", action="store_true", help="Delete recorded research telemetry on withdrawal")

    coh = sub.add_parser("assign-cohort", help="Assign cohort_type and study_condition metadata (without altering consent)")
    coh.add_argument("--learner-id", required=True)
    coh.add_argument("--cohort", choices=["synthetic", "developer_test", "pilot", "human_participant"], required=True)
    coh.add_argument("--condition", choices=["adaptive", "static", "observational"], default=None)
    coh.add_argument(
        "--retention-policy",
        choices=["standard_90d", "course_semester_180d"],
        default="standard_90d",
    )

    ret = sub.add_parser(
        "retention",
        help="Evaluate or enforce automated research telemetry retention (dry-run by default; requires --execute to purge)",
    )
    ret_mode = ret.add_mutually_exclusive_group(required=False)
    ret_mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview eligible expirations without deleting any telemetry or modifying governance rows (default)",
    )
    ret_mode.add_argument(
        "--execute",
        action="store_true",
        help="Explicitly execute permanent deletion of eligible expired research telemetry (identity & operational records preserved)",
    )
    ret.add_argument("--as-of", default=None, help="Optional ISO-8601 UTC evaluation timestamp")
    ret.add_argument(
        "--include-imported",
        action="store_true",
        help="Also purge expired imported research dataset bundles older than --imported-days",
    )
    ret.add_argument("--imported-days", type=int, default=180, help="Retention days for imported datasets (default: 180)")
    ret.add_argument(
        "--cohort",
        action="append",
        choices=["synthetic", "developer_test", "pilot", "human_participant"],
        default=[],
        help="Optional cohort_type filter (repeatable)",
    )
    ret.add_argument("--json", action="store_true", help="Emit full structured RetentionCleanupRecord JSON")

    args = parser.parse_args()
    storage = LearnerStorage(db_path=args.db_path)

    if args.command == "export":
        cohorts = cast(list[CohortType], args.cohort or ["human_participant"])
        bundle = export_research_dataset(
            storage,
            ResearchExportRequest(
                dataset_version=args.dataset_version,
                cohort_types=cohorts,
                require_consent=not args.no_require_consent,
                include_unattributed_dev_events=args.include_unattributed_dev,
            ),
        )
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(bundle.model_dump_json(indent=2), encoding="utf-8")
        print(
            f"Exported {bundle.metadata.dataset_id} ({bundle.metadata.cohort_type}): "
            f"{bundle.metadata.learning_event_count} learning events, "
            f"{bundle.metadata.development_event_count} dev events -> {out_path}"
        )
        return

    if args.command == "validate":
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        bundle_opt, issues = validate_research_dataset_bundle(
            raw,
            verify_checksum=not args.skip_checksum,
            allow_mixed_cohorts=args.allow_mixed_cohorts,
        )
        if bundle_opt is None:
            for iss in issues:
                print(f"[{iss.severity.upper()}] {iss.code}: {iss.message}")
            raise SystemExit(1)
        print(
            f"VALID {bundle_opt.metadata.dataset_id} (schema={bundle_opt.metadata.schema_version}, "
            f"cohort={bundle_opt.metadata.cohort_type}, checksum={bundle_opt.metadata.checksum_sha256[:12]}...)"
        )
        return

    if args.command == "import":
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        resp = import_research_dataset(
            storage,
            ResearchImportRequest(
                bundle=raw,
                verify_checksum=not args.skip_checksum,
                allow_mixed_cohorts=args.allow_mixed_cohorts,
            ),
        )
        print(
            f"Imported {resp.summary.dataset_id} ({resp.summary.cohort_type}): "
            f"{resp.summary.learning_event_count} learning events, {resp.summary.development_event_count} dev events"
        )
        return

    if args.command == "consent":
        gov = storage.update_participant_consent(
            args.learner_id,
            ConsentUpdateRequest(
                consent_status=cast(Literal["granted", "declined", "withdrawn"], args.status),
                consent_version=args.consent_version,
                purge_telemetry=args.purge,
            ),
        )
        print(
            f"Consent updated for {gov.pseudonym_id}: status={gov.consent_status}, "
            f"participation={gov.evaluation_participation}, retention={gov.retention_policy}"
        )
        return

    if args.command == "assign-cohort":
        gov = storage.assign_participant_cohort(
            args.learner_id,
            CohortAssignmentRequest(
                cohort_type=cast(CohortType, args.cohort),
                study_condition=cast(StudyCondition | None, args.condition),
                retention_policy=cast(Literal["standard_90d", "course_semester_180d", "withdrawn_purge"], args.retention_policy),
            ),
        )
        print(
            f"Cohort assigned for {gov.pseudonym_id}: cohort={gov.cohort_type}, "
            f"condition={gov.study_condition}, consent={gov.consent_status}, retention={gov.retention_policy}"
        )
        return

    if args.command == "retention":
        cohorts_opt = cast(list[CohortType], args.cohort) if args.cohort else None
        record = run_retention_cleanup(
            storage,
            RetentionCleanupRequest(
                dry_run=not bool(args.execute),
                as_of=args.as_of,
                include_imported_datasets=bool(args.include_imported),
                imported_retention_days=args.imported_days,
                cohort_types=cohorts_opt,
            ),
        )
        if args.json:
            print(record.model_dump_json(indent=2))
            return
        mode_label = "DRY-RUN" if record.dry_run else "EXECUTE"
        print(
            f"[{mode_label}] cleanup_id={record.cleanup_id} status={record.status} "
            f"as_of={record.as_of_timestamp} affected_participants={record.affected_participants} "
            f"affected_records={record.affected_records} skipped_unknown_policy={record.skipped_unknown_policy}"
        )
        print(f"  deleted_counts_by_table={record.deleted_counts_by_table}")
        if record.affected_pseudonyms:
            print(f"  affected_pseudonyms={','.join(record.affected_pseudonyms)}")
        for warn in record.warnings:
            print(f"  [WARNING] {warn}")
        for err in record.errors:
            print(f"  [ERROR] {err}")


if __name__ == "__main__":
    main()
