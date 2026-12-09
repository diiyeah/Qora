"""Automated research telemetry retention tests (Improvement 1)."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from packages.schema.adaptive import (
    CohortAssignmentRequest,
    ConsentUpdateRequest,
    LoginRequest,
    RegisterRequest,
    ResearchExportRequest,
    RetentionCleanupRequest,
    SubmitAttemptRequest,
    WorkspaceCreateRequest,
)
from packages.schema.models import Circuit, CircuitMetadata, Gate, Measurement
from services.api.adaptive.curriculum import TASKS_BY_ID
from services.api.adaptive.lessons import LESSONS
from services.api.adaptive.mastery import parse_iso_timestamp
from services.api.adaptive.service import AdaptiveLearningService
from services.api.adaptive.storage import LearnerStorage
from services.api.errors import PlatformError
from services.api.main import app
from services.api.research.pipeline import (
    FORBIDDEN_PII_AND_SECRET_KEYS,
    export_research_dataset,
    import_research_dataset,
)
from services.api.research.retention import run_retention_cleanup


def _utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _register_learner(
    storage: LearnerStorage,
    username: str,
    *,
    email: str | None = None,
) -> tuple[str, str]:
    auth = storage.register_user(
        RegisterRequest(
            username=username,
            display_name=f"Student {username}",
            email=email or f"{username}@example.edu",
            password="RetentionPassword!9",
            experience_level="beginner",
            role="learner",
        )
    )
    return auth.user.learner_id, auth.access_token


def _seed_operational_and_research_records(
    storage: LearnerStorage,
    learner_id: str,
    *,
    created_at: str,
    circuit: Circuit,
) -> None:
    """Seed both operational learning rows and research telemetry rows for one learner."""
    service = AdaptiveLearningService(storage=storage)
    task_ref_circuit = TASKS_BY_ID["task_bit_flip_x"].verification.reference_circuit
    service.submit_attempt(
        learner_id,
        SubmitAttemptRequest(
            task_id="task_bit_flip_x",
            submission_type="circuit",
            circuit=task_ref_circuit,
            assessment_phase="pre_test",
            duration_seconds=12.0,
        ),
    )
    lesson_id = LESSONS[0].lesson_id
    storage.upsert_lesson_progress(
        learner_id=learner_id,
        lesson_id=lesson_id,
        stage="quiz",
        quiz_score=0.9,
    )
    storage.create_workspace(
        WorkspaceCreateRequest(
            name=f"ws-{learner_id}",
            learner_id=learner_id,
            circuit_schema=circuit.model_dump(mode="json"),
            code="qc = QuantumCircuit(1, 1)\nqc.x(0)\n",
            selected_backend="aer_simulator",
        )
    )
    storage.log_development_ai_event(
        learner_id=learner_id,
        event_type="diagnosis",
        task_id="task_bit_flip_x",
        ai_diagnosis_category="missing_entanglement",
        diagnosis_ground_truth="missing_entanglement",
        diagnosis_correct=True,
        execution_outcome="success",
        created_at=created_at,
    )
    storage.log_ai_interaction(
        learner_id=learner_id,
        interaction_type="explain",
        provider="deterministic",
        prompt_summary="explain circuit",
        response_payload={"summary": "Bit-flip explanation"},
    )
    # Backdate operational/research timestamps consistently for deterministic age-window checks.
    with storage._connect() as conn:
        conn.execute("UPDATE ai_interactions SET created_at = ? WHERE learner_id = ?", (created_at, learner_id))
        conn.execute("UPDATE development_ai_events SET created_at = ? WHERE learner_id = ?", (created_at, learner_id))
        conn.execute("UPDATE attempt_logs SET submitted_at = ? WHERE learner_id = ?", (created_at, learner_id))


def _set_consent_start_timestamp(
    storage: LearnerStorage,
    learner_id: str,
    *,
    consent_timestamp: str,
    withdrawn_at: str | None = None,
) -> None:
    with storage._connect() as conn:
        conn.execute(
            """
            UPDATE participant_governance
            SET consent_timestamp = ?,
                withdrawn_at = COALESCE(?, withdrawn_at)
            WHERE learner_id = ?
            """,
            (consent_timestamp, withdrawn_at, learner_id),
        )


def _bell_circuit() -> Circuit:
    return Circuit(
        num_qubits=2,
        num_clbits=2,
        gates=[
            Gate(name="h", qubits=[0], params=[], layer=0),
            Gate(name="cx", qubits=[0, 1], params=[], layer=1),
        ],
        measurements=[Measurement(qubit=0, clbit=0), Measurement(qubit=1, clbit=1)],
        metadata=CircuitMetadata(framework="qiskit"),
    )


def _table_count(storage: LearnerStorage, table: str, learner_id: str | None = None) -> int:
    with storage._connect() as conn:
        if learner_id is None:
            row = conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
        else:
            row = conn.execute(f"SELECT COUNT(*) AS c FROM {table} WHERE learner_id = ?", (learner_id,)).fetchone()
    assert row is not None
    return int(row["c"])


def test_retention_younger_records_and_standard_vs_semester_policies(tmp_path: Path) -> None:
    """Verify standard_90d and course_semester_180d boundaries protect younger active records and purge older ones."""
    storage = LearnerStorage(db_path=tmp_path / "policies.db")
    base_dt = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    base_iso = _utc_iso(base_dt)

    alice_id, _ = _register_learner(storage, "alice_90d")
    bob_id, _ = _register_learner(storage, "bob_180d")

    storage.assign_participant_cohort(
        alice_id,
        CohortAssignmentRequest(cohort_type="human_participant", retention_policy="standard_90d"),
    )
    storage.update_participant_consent(alice_id, ConsentUpdateRequest(consent_status="granted"))
    _set_consent_start_timestamp(storage, alice_id, consent_timestamp=base_iso)

    storage.assign_participant_cohort(
        bob_id,
        CohortAssignmentRequest(cohort_type="human_participant", retention_policy="course_semester_180d"),
    )
    storage.update_participant_consent(bob_id, ConsentUpdateRequest(consent_status="granted"))
    # Re-apply semester policy after consent (since update_participant_consent defaults standard_90d)
    storage.assign_participant_cohort(
        bob_id,
        CohortAssignmentRequest(cohort_type="human_participant", retention_policy="course_semester_180d"),
    )
    _set_consent_start_timestamp(storage, bob_id, consent_timestamp=base_iso)

    circuit = _bell_circuit()
    _seed_operational_and_research_records(storage, alice_id, created_at=base_iso, circuit=circuit)
    _seed_operational_and_research_records(storage, bob_id, created_at=base_iso, circuit=circuit)

    # Just before 90d (89d 23h): both active & protected
    at_89d = _utc_iso(base_dt + timedelta(days=89, hours=23))
    r89 = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=at_89d))
    assert r89.status == "success"
    assert r89.affected_participants == 0
    assert r89.affected_records == 0
    assert _table_count(storage, "development_ai_events", alice_id) >= 1
    assert _table_count(storage, "ai_interactions", alice_id) == 1
    assert _table_count(storage, "development_ai_events", bob_id) >= 1

    # At 120d: alice (90d) expires, bob (180d) stays active & exportable
    at_120d = _utc_iso(base_dt + timedelta(days=120))
    r120 = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=at_120d))
    assert r120.status == "success"
    assert r120.affected_participants == 1
    assert _table_count(storage, "development_ai_events", alice_id) == 0
    assert _table_count(storage, "ai_interactions", alice_id) == 0
    assert _table_count(storage, "development_ai_events", bob_id) >= 1
    assert _table_count(storage, "ai_interactions", bob_id) == 1
    assert storage.get_participant_governance(alice_id).research_expired_at == at_120d
    assert storage.get_participant_governance(bob_id).research_expired_at is None

    # Export at 120d keeps bob while excluding expired alice
    bundle_120 = export_research_dataset(
        storage,
        ResearchExportRequest(cohort_types=["human_participant"], dataset_version="1.0.0"),
        exported_at=at_120d,
    )
    assert bundle_120.metadata.inclusion_audit.participants_included == 1
    assert bundle_120.metadata.inclusion_audit.excluded_expired == 1

    # At 180d: bob (180d) now expires cleanly
    at_180d = _utc_iso(base_dt + timedelta(days=180))
    r180 = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=at_180d))
    assert r180.status == "success"
    assert r180.affected_participants == 1
    assert _table_count(storage, "development_ai_events", bob_id) == 0
    assert _table_count(storage, "ai_interactions", bob_id) == 0
    assert storage.get_participant_governance(bob_id).research_expired_at == at_180d


def test_retention_unknown_invalid_policy_and_dry_run_safety(tmp_path: Path) -> None:
    """Unknown/invalid policies or missing timestamps never authorize deletion; dry-run makes zero deletions."""
    storage = LearnerStorage(db_path=tmp_path / "safety.db")
    old_dt = datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    old_iso = _utc_iso(old_dt)
    now_iso = _utc_iso(old_dt + timedelta(days=365))

    unk_id, _ = _register_learner(storage, "unknown_policy_user")
    bad_ts_id, _ = _register_learner(storage, "bad_timestamp_user")
    exp_id, _ = _register_learner(storage, "expired_user")

    circuit = _bell_circuit()
    for lid in (unk_id, bad_ts_id, exp_id):
        storage.assign_participant_cohort(lid, CohortAssignmentRequest(cohort_type="pilot"))
        storage.update_participant_consent(lid, ConsentUpdateRequest(consent_status="granted"))
        _seed_operational_and_research_records(storage, lid, created_at=old_iso, circuit=circuit)

    # Inject unknown policy and malformed timestamp directly in SQLite to simulate legacy/corrupt state
    with storage._connect() as conn:
        conn.execute(
            "UPDATE participant_governance SET retention_policy = 'legacy_forever_unknown', consent_timestamp = ? WHERE learner_id = ?",
            (old_iso, unk_id),
        )
        conn.execute(
            "UPDATE participant_governance SET consent_timestamp = 'not-an-iso-date' WHERE learner_id = ?",
            (bad_ts_id,),
        )
        conn.execute(
            "UPDATE participant_governance SET consent_timestamp = ? WHERE learner_id = ?",
            (old_iso, exp_id),
        )

    dev_before = _table_count(storage, "development_ai_events")
    ai_before = _table_count(storage, "ai_interactions")

    # Dry-run: previews ONLY expired user, mutates ZERO participant/telemetry rows
    dry = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=True, as_of=now_iso))
    assert dry.dry_run is True
    assert dry.status == "success"
    assert dry.skipped_unknown_policy == 1
    assert dry.affected_participants == 1
    assert dry.affected_records == (
        _table_count(storage, "development_ai_events", exp_id) + _table_count(storage, "ai_interactions", exp_id)
    )
    assert _table_count(storage, "development_ai_events") == dev_before
    assert _table_count(storage, "ai_interactions") == ai_before
    assert storage.get_participant_governance(exp_id).research_expired_at is None
    assert storage.get_participant_governance(exp_id).evaluation_participation is True

    # Invalid as_of must fail loudly with 422
    with pytest.raises(PlatformError) as exc_info:
        run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=True, as_of="not-a-timestamp"))
    assert exc_info.value.status_code == 422

    # Execute: unknown & invalid-ts stay completely untouched; only expired user's telemetry is purged
    exec_rec = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=now_iso))
    assert exec_rec.status == "success"
    assert exec_rec.skipped_unknown_policy == 1
    assert exec_rec.affected_participants == 1
    assert _table_count(storage, "development_ai_events", unk_id) >= 1
    assert _table_count(storage, "ai_interactions", unk_id) == 1
    assert _table_count(storage, "development_ai_events", bad_ts_id) >= 1
    assert _table_count(storage, "development_ai_events", exp_id) == 0
    assert _table_count(storage, "ai_interactions", exp_id) == 0


def test_retention_preserves_identity_auth_operational_data_and_excludes_exports(tmp_path: Path) -> None:
    """Expiration preserves users/sessions/mastery/attempts/lessons/workspaces and consent history while excluding exports."""
    storage = LearnerStorage(db_path=tmp_path / "separation.db")
    old_dt = datetime(2026, 1, 10, 0, 0, 0, tzinfo=timezone.utc)
    old_iso = _utc_iso(old_dt)
    later_iso = _utc_iso(old_dt + timedelta(days=100))

    expired_id, expired_token = _register_learner(storage, "expired_student")
    withdrawn_id, _ = _register_learner(storage, "withdrawn_student")
    non_research_id, _ = _register_learner(storage, "operational_only_student")

    circuit = _bell_circuit()
    for lid in (expired_id, withdrawn_id, non_research_id):
        _seed_operational_and_research_records(storage, lid, created_at=old_iso, circuit=circuit)

    # Expired student consented 100d ago
    storage.assign_participant_cohort(expired_id, CohortAssignmentRequest(cohort_type="human_participant"))
    storage.update_participant_consent(
        expired_id, ConsentUpdateRequest(consent_status="granted", consent_version="irb-v2")
    )
    _set_consent_start_timestamp(storage, expired_id, consent_timestamp=old_iso)

    # Withdrawn student withdrew (without immediate purge) 100d ago
    storage.assign_participant_cohort(withdrawn_id, CohortAssignmentRequest(cohort_type="human_participant"))
    storage.update_participant_consent(
        withdrawn_id, ConsentUpdateRequest(consent_status="granted", consent_version="irb-v2")
    )
    storage.update_participant_consent(
        withdrawn_id, ConsentUpdateRequest(consent_status="withdrawn", consent_version="irb-v2", purge_telemetry=False)
    )
    withdrawn_ts = _utc_iso(old_dt + timedelta(days=1))
    _set_consent_start_timestamp(storage, withdrawn_id, consent_timestamp=old_iso, withdrawn_at=withdrawn_ts)

    # Even BEFORE cleanup executes, export excludes BOTH withdrawn and expired participants!
    pre_export = export_research_dataset(
        storage,
        ResearchExportRequest(cohort_types=["human_participant"], dataset_version="pre-clean"),
        exported_at=later_iso,
    )
    assert pre_export.metadata.inclusion_audit.participants_included == 0
    assert pre_export.metadata.inclusion_audit.excluded_withdrawn == 1
    assert pre_export.metadata.inclusion_audit.excluded_expired == 1

    # Now execute retention cleanup
    res = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=later_iso))
    assert res.status == "success"
    assert res.affected_participants == 2

    # 1) Identity & auth strictly preserved (token still valid, learner & user intact)
    auth_user = storage.get_user_from_token(expired_token)
    assert auth_user.learner_id == expired_id
    assert _table_count(storage, "users") == 3
    assert _table_count(storage, "learners") == 3
    assert _table_count(storage, "learning_sessions", expired_id) >= 1

    # 2) Consent & withdrawal history strictly preserved (never overwritten)
    exp_gov = storage.get_participant_governance(expired_id)
    assert exp_gov.consent_status == "granted"
    assert exp_gov.consent_version == "irb-v2"
    assert exp_gov.consent_timestamp == old_iso
    assert exp_gov.research_expired_at == later_iso
    assert exp_gov.evaluation_participation is False

    wd_gov = storage.get_participant_governance(withdrawn_id)
    assert wd_gov.consent_status == "withdrawn"
    assert wd_gov.withdrawn_at == withdrawn_ts
    assert wd_gov.research_expired_at == later_iso

    # 3) Operational learning records strictly preserved for expired participant
    assert _table_count(storage, "attempt_logs", expired_id) == 1
    assert _table_count(storage, "lesson_progress", expired_id) == 1
    assert _table_count(storage, "workspaces", expired_id) == 1
    assert _table_count(storage, "concept_mastery", expired_id) >= 1

    # 4) Non-research operational learner ('not_requested') was completely untouched
    assert _table_count(storage, "development_ai_events", non_research_id) >= 1
    assert _table_count(storage, "ai_interactions", non_research_id) == 1

    # 5) Expired participants' research telemetry is gone
    assert _table_count(storage, "development_ai_events", expired_id) == 0
    assert _table_count(storage, "ai_interactions", expired_id) == 0
    assert _table_count(storage, "development_ai_events", withdrawn_id) == 0
    assert _table_count(storage, "ai_interactions", withdrawn_id) == 0


def test_retention_idempotency_audit_privacy_and_partial_failure_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Partial failures isolate damage so unrelated records succeed and subsequent retries finish cleanly."""
    storage = LearnerStorage(db_path=tmp_path / "partial.db")
    old_dt = datetime(2026, 2, 1, 0, 0, 0, tzinfo=timezone.utc)
    old_iso = _utc_iso(old_dt)
    run_iso = _utc_iso(old_dt + timedelta(days=95))

    p1_id, _ = _register_learner(storage, "alpha_partial", email="alpha@secret-mail.edu")
    p2_id, _ = _register_learner(storage, "beta_partial", email="beta@secret-mail.edu")

    circuit = _bell_circuit()
    for lid in (p1_id, p2_id):
        storage.assign_participant_cohort(lid, CohortAssignmentRequest(cohort_type="pilot"))
        storage.update_participant_consent(lid, ConsentUpdateRequest(consent_status="granted"))
        _set_consent_start_timestamp(storage, lid, consent_timestamp=old_iso)
        _seed_operational_and_research_records(storage, lid, created_at=old_iso, circuit=circuit)

    # Determine sorted pseudonym order to fault deterministically on the second participant
    sorted_govs = sorted(storage.list_participant_governance(), key=lambda g: g.pseudonym_id)
    first_lid = sorted_govs[0].learner_id
    second_lid = sorted_govs[1].learner_id

    orig_purge = storage.purge_expired_participant_research_data

    def _flaky_purge(learner_id: str, *, as_of_iso: str) -> dict[str, int]:
        if learner_id == second_lid:
            raise RuntimeError(f"Simulated write fault for {learner_id}")
        return orig_purge(learner_id, as_of_iso=as_of_iso)

    monkeypatch.setattr(storage, "purge_expired_participant_research_data", _flaky_purge)

    partial = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=run_iso))
    assert partial.status == "partial_failure"
    assert partial.affected_participants == 1
    assert len(partial.errors) == 1
    # Error message must sanitize learner_id -> pseudonym_id and strip emails
    assert second_lid not in partial.errors[0]
    assert sorted_govs[1].pseudonym_id in partial.errors[0]

    # First participant succeeded cleanly; second participant untouched for safe retry
    assert _table_count(storage, "development_ai_events", first_lid) == 0
    assert storage.get_participant_governance(first_lid).research_expired_at == run_iso
    assert _table_count(storage, "development_ai_events", second_lid) >= 1
    assert storage.get_participant_governance(second_lid).research_expired_at is None

    # Retry with healthy storage finishes second participant cleanly and idempotently skips first
    monkeypatch.undo()
    retry = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=run_iso))
    assert retry.status == "success"
    assert retry.affected_participants == 1
    assert _table_count(storage, "development_ai_events", second_lid) == 0
    assert storage.get_participant_governance(second_lid).research_expired_at == run_iso

    # Repeated third run is a complete idempotent no-op
    third = run_retention_cleanup(storage, RetentionCleanupRequest(dry_run=False, as_of=run_iso))
    assert third.status == "success"
    assert third.affected_participants == 0
    assert third.affected_records == 0

    # Audit log privacy verification: zero direct PII/secrets stored in retention_cleanup_logs
    logs = storage.list_retention_cleanup_logs()
    assert len(logs) == 3
    serialized_logs = json.dumps([l.model_dump(mode="json") for l in logs])
    assert p1_id not in serialized_logs
    assert p2_id not in serialized_logs
    assert "secret-mail.edu" not in serialized_logs
    assert "alpha_partial" not in serialized_logs
    for forbidden_key in ("email", "username", "display_name", "learner_id", "password_hash"):
        assert f'"{forbidden_key}"' not in serialized_logs
    assert FORBIDDEN_PII_AND_SECRET_KEYS


def test_retention_imported_datasets_and_api_rbac_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify optional imported-dataset retention, staff RBAC on retention API endpoints, and CLI dry-run/execute."""
    db_file = tmp_path / "cli_rbac.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))
    monkeypatch.setenv("QORA_STRICT_AUTH", "true")

    storage = LearnerStorage(db_path=db_file)
    old_dt = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    old_iso = _utc_iso(old_dt)
    run_iso = _utc_iso(old_dt + timedelta(days=190))

    learner_id, learner_token = _register_learner(storage, "cli_participant")
    staff = storage.bootstrap_privileged_user(
        username="retention_researcher",
        password="StaffPassword!9",
        display_name="Retention Admin",
        role="researcher",
    )
    staff_token = storage.authenticate_user(
        LoginRequest(username_or_email=staff.username, password="StaffPassword!9")
    ).access_token

    storage.assign_participant_cohort(learner_id, CohortAssignmentRequest(cohort_type="human_participant"))
    storage.update_participant_consent(learner_id, ConsentUpdateRequest(consent_status="granted"))
    _set_consent_start_timestamp(storage, learner_id, consent_timestamp=old_iso)
    _seed_operational_and_research_records(storage, learner_id, created_at=old_iso, circuit=_bell_circuit())

    # Export a clean bundle before expiration (using old_iso) and re-import twice (old + recent)
    bundle = export_research_dataset(
        storage,
        ResearchExportRequest(cohort_types=["human_participant"], dataset_version="imp-test"),
        exported_at=old_iso,
    )
    import_research_dataset(storage, __import__("packages.schema.adaptive", fromlist=["ResearchImportRequest"]).ResearchImportRequest(bundle=bundle.model_dump(mode="json")))
    with storage._connect() as conn:
        conn.execute("UPDATE imported_research_datasets SET imported_at = ? WHERE dataset_id = ?", (old_iso, bundle.metadata.dataset_id))

    # RBAC checks via FastAPI TestClient
    with TestClient(app) as client:
        assert client.post("/v1/research/retention/run", json={"dry_run": True}).status_code == 401
        assert (
            client.post(
                "/v1/research/retention/run",
                json={"dry_run": True},
                headers={"Authorization": f"Bearer {learner_token}"},
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/v1/research/retention/logs",
                headers={"Authorization": f"Bearer {learner_token}"},
            ).status_code
            == 403
        )

        # Staff dry-run leaves imported dataset and participant telemetry intact
        dry_resp = client.post(
            "/v1/research/retention/run",
            json={"dry_run": True, "as_of": run_iso, "include_imported_datasets": True, "imported_retention_days": 180},
            headers={"Authorization": f"Bearer {staff_token}"},
        )
        assert dry_resp.status_code == 200
        dry_body = dry_resp.json()
        assert dry_body["dry_run"] is True
        assert dry_body["affected_participants"] == 1
        assert _table_count(storage, "development_ai_events", learner_id) >= 1
        assert len(storage.list_imported_research_datasets()) == 1

    # CLI --dry-run preserves data; CLI --execute cleans telemetry + imported dataset
    cli_dry = subprocess.run(
        [
            sys.executable,
            "scripts/research_data.py",
            "--db-path",
            str(db_file),
            "retention",
            "--dry-run",
            "--as-of",
            run_iso,
            "--include-imported",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    dry_cli_payload = json.loads(cli_dry.stdout)
    assert dry_cli_payload["dry_run"] is True
    assert _table_count(storage, "development_ai_events", learner_id) >= 1

    cli_exec = subprocess.run(
        [
            sys.executable,
            "scripts/research_data.py",
            "--db-path",
            str(db_file),
            "retention",
            "--execute",
            "--as-of",
            run_iso,
            "--include-imported",
            "--json",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    exec_cli_payload = json.loads(cli_exec.stdout)
    assert exec_cli_payload["dry_run"] is False
    assert exec_cli_payload["status"] == "success"
    assert exec_cli_payload["affected_participants"] == 1
    assert _table_count(storage, "development_ai_events", learner_id) == 0
    assert _table_count(storage, "ai_interactions", learner_id) == 0
    assert len(storage.list_imported_research_datasets()) == 0
    assert parse_iso_timestamp(exec_cli_payload["executed_at"]) >= parse_iso_timestamp(old_iso)

    with TestClient(app) as client:
        logs_resp = client.get(
            "/v1/research/retention/logs",
            headers={"Authorization": f"Bearer {staff_token}"},
        )
        assert logs_resp.status_code == 200
        assert len(logs_resp.json()) >= 3


def test_v5_to_v6_migration_compatibility_and_legacy_unknown_policy(tmp_path: Path) -> None:
    """Verify upgrading an existing v5 database cleanly adds v6 schema without altering or corrupting data."""
    import sqlite3

    db_file = tmp_path / "legacy_v5.db"
    old_dt = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    old_iso = _utc_iso(old_dt)
    run_iso = _utc_iso(old_dt + timedelta(days=100))

    # Build a valid DB first, strip v6 artifacts to simulate an exact v5 pre-upgrade state,
    # then re-open via LearnerStorage to verify additive v5 -> v6 migration.
    initial = LearnerStorage(db_path=db_file)
    alice_id, _ = _register_learner(initial, "v5_alice")
    initial.assign_participant_cohort(alice_id, CohortAssignmentRequest(cohort_type="human_participant"))
    initial.update_participant_consent(alice_id, ConsentUpdateRequest(consent_status="granted"))
    _set_consent_start_timestamp(initial, alice_id, consent_timestamp=old_iso)
    _seed_operational_and_research_records(initial, alice_id, created_at=old_iso, circuit=_bell_circuit())

    with sqlite3.connect(db_file) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("DELETE FROM schema_migrations WHERE version = 'v6_automated_research_retention'")
        conn.execute("DROP TABLE IF EXISTS retention_cleanup_logs")
        conn.execute("ALTER TABLE participant_governance DROP COLUMN research_expired_at")

    upgraded = LearnerStorage(db_path=db_file)
    with upgraded._connect() as conn:
        migrations = {str(r["version"]) for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(participant_governance)").fetchall()}
    assert "v5_consent_and_research_telemetry" in migrations
    assert "v6_automated_research_retention" in migrations
    assert "research_expired_at" in cols

    gov_after_upgrade = upgraded.get_participant_governance(alice_id)
    assert gov_after_upgrade.consent_status == "granted"
    assert gov_after_upgrade.research_expired_at is None

    res = run_retention_cleanup(upgraded, RetentionCleanupRequest(dry_run=False, as_of=run_iso))
    assert res.status == "success"
    assert res.affected_participants == 1
    assert _table_count(upgraded, "development_ai_events", alice_id) == 0
    assert _table_count(upgraded, "attempt_logs", alice_id) == 1
