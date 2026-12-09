"""SQLite persistence layer with versioned migrations (v1-v3) for QORA Phase 3."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any, Iterator, Literal, cast
import uuid

from packages.schema.adaptive import (
    AssessmentPhase,
    AttemptRecord,
    AuthResponse,
    AuthUserInfo,
    CohortAssignmentRequest,
    CohortConceptStat,
    CohortMisconceptionStat,
    CohortType,
    ConceptMasteryState,
    ConsentStatus,
    ConsentUpdateRequest,
    CreateLearnerRequest,
    DatasetCohortScope,
    DiagnosisStatus,
    EvaluationFeedback,
    ExperienceLevel,
    GeneratedChallengeRecord,
    InstructorAnalyticsResponse,
    LearnerProfileResponse,
    LearnerSummary,
    LessonProgressState,
    LessonStage,
    LoginRequest,
    MasteryRuleBreakdown,
    MasteryRuleTrace,
    MasteryStatus,
    MisconceptionDiagnosis,
    ParticipantGovernanceStatus,
    RecommendationItem,
    RecommendationResponse,
    RegisterRequest,
    ResearchDatasetBundle,
    ResearchDatasetMetadata,
    ResearchDatasetSummary,
    ResearchDevelopmentEvent,
    ResearchLearningEvent,
    RetentionCleanupRecord,
    RetentionParticipantAction,
    RetentionRunStatus,
    RoleInviteCreatedResponse,
    RoleInviteSummary,
    StudyCondition,
    TaskSpecSummary,
    WorkspaceCreateRequest,
    WorkspaceRecord,
)
from packages.schema.models import Circuit, Gate
from services.api.adaptive.auth import (
    create_access_token,
    decode_access_token,
    get_demo_learner_id,
    hash_invite_code,
    hash_password,
    verify_env_invite_code,
    verify_password,
)
from services.api.adaptive.curriculum import (
    CONCEPTS,
    CONCEPTS_BY_ID,
    InternalTaskSpec,
    TaskVerificationSpec,
    TestCaseSpec,
)
from services.api.adaptive.lessons import LESSONS, LESSONS_BY_ID
from services.api.adaptive.mastery import (
    parse_iso_timestamp,
    recommend_difficulty_tier,
    status_display_label,
    utc_now_iso,
)
from services.api.errors import PlatformError
from services.api.adaptive.postgres_compat import PostgresConnection, create_postgres_engine

DEFAULT_DB_PATH = Path("data/qora.db")


_ETHICS_NOTICE = (
    "Research participation requires explicit participant consent. Institutional ethics / IRB approval "
    "must be obtained prior to collecting or analyzing human-subject classroom data. Pseudonymous IDs "
    "reduce direct exposure but are not equivalent to irreversible anonymization."
)
_DEFAULT_RESEARCH_SALT = "qora-dev-research-pseudonym-salt"


def compute_pseudonym_id(learner_id: str) -> str:
    """Compute a stable salted HMAC-SHA256 pseudonymous participant identifier separate from direct PII."""
    salt = os.environ.get("QORA_RESEARCH_SALT", _DEFAULT_RESEARCH_SALT).encode("utf-8")
    digest = hmac.new(salt, f"qora-research:{learner_id}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"p_{digest[:16]}"


def get_db_path() -> str:
    return os.environ.get("QORA_DB_PATH", str(DEFAULT_DB_PATH))


def get_database_url() -> str | None:
    """Return the configured PostgreSQL URL, if present."""
    url = os.environ.get("QORA_DATABASE_URL")
    if not url:
        return None
    return _normalize_database_url(url)


def _normalize_database_url(url: str) -> str:
    # Accept the conventional SQLAlchemy psycopg URL as well as libpq URLs.
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def _refresh_prerequisites_met(
    states: list[ConceptMasteryState],
    prereq_threshold: float = 0.60,
) -> list[ConceptMasteryState]:
    scores = {s.concept_id: s.mastery_score for s in states}
    refreshed: list[ConceptMasteryState] = []
    for state in states:
        met = all(scores.get(p, 0.0) >= prereq_threshold for p in state.prerequisites)
        refreshed.append(state.model_copy(update={"prerequisites_met": met}))
    return refreshed


_MIGRATION_LOCK = threading.Lock()


class LearnerStorage:
    """Persistent SQLite or PostgreSQL storage with explicit schema migrations."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        configured_url = get_database_url() if db_path is None else None
        direct_value = str(db_path) if db_path is not None else None
        self.database_url = (
            _normalize_database_url(direct_value)
            if direct_value is not None
            and direct_value.startswith(("postgres://", "postgresql://", "postgresql+psycopg://"))
            else configured_url
        )
        self.db_path = str(db_path) if db_path is not None and self.database_url is None else get_db_path()
        self._postgres_engine: Any | None = (
            create_postgres_engine(self.database_url) if self.database_url is not None else None
        )
        self._memory_conn: sqlite3.Connection | None = None
        if self.database_url is None and self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._run_migrations()

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        if self.database_url is not None:
            assert self._postgres_engine is not None
            conn: Any = PostgresConnection(self._postgres_engine)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
            return

        if self.db_path == ":memory:":
            if self._memory_conn is None:
                self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._memory_conn.row_factory = sqlite3.Row
                self._memory_conn.execute("PRAGMA foreign_keys = ON")
            yield self._memory_conn
            self._memory_conn.commit()
            return

        conn = sqlite3.connect(self.db_path, timeout=15.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _run_migrations(self) -> None:
        with _MIGRATION_LOCK, self._connect() as conn:
            if self.database_url is not None:
                # Serialize schema changes across API workers/processes.
                conn.execute("SELECT pg_advisory_xact_lock(743128019)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
                """
            )
            applied = {
                str(r["version"])
                for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
            }

            if "v1_core_adaptive" not in applied:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS learners (
                        learner_id TEXT PRIMARY KEY,
                        display_name TEXT NOT NULL,
                        email TEXT,
                        experience_level TEXT NOT NULL,
                        learning_goal TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS concept_mastery (
                        learner_id TEXT NOT NULL,
                        concept_id TEXT NOT NULL,
                        mastery_score REAL NOT NULL,
                        status TEXT NOT NULL,
                        confidence REAL NOT NULL,
                        attempt_count INTEGER NOT NULL,
                        success_count INTEGER NOT NULL,
                        consecutive_successes INTEGER NOT NULL,
                        consecutive_failures INTEGER NOT NULL,
                        last_practiced_at TEXT,
                        rule_breakdown_json TEXT,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (learner_id, concept_id),
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS attempt_logs (
                        attempt_id TEXT PRIMARY KEY,
                        learner_id TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        primary_concept_id TEXT NOT NULL,
                        concept_ids_json TEXT NOT NULL,
                        submitted_at TEXT NOT NULL,
                        passed INTEGER NOT NULL,
                        score REAL NOT NULL,
                        hints_used INTEGER NOT NULL,
                        duration_seconds REAL NOT NULL,
                        submission_type TEXT NOT NULL,
                        circuit_json TEXT,
                        evaluation_json TEXT NOT NULL,
                        mastery_before_json TEXT NOT NULL,
                        mastery_after_json TEXT NOT NULL,
                        mastery_traces_json TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_attempt_logs_learner_time
                        ON attempt_logs (learner_id, submitted_at);

                    CREATE TABLE IF NOT EXISTS recommendation_logs (
                        recommendation_id TEXT PRIMARY KEY,
                        learner_id TEXT NOT NULL,
                        generated_at TEXT NOT NULL,
                        strategy TEXT NOT NULL,
                        items_json TEXT NOT NULL,
                        learner_state_snapshot_json TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_recommendation_logs_learner_time
                        ON recommendation_logs (learner_id, generated_at);

                    CREATE TABLE IF NOT EXISTS workspaces (
                        workspace_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        learner_id TEXT,
                        circuit_schema_json TEXT NOT NULL,
                        code TEXT NOT NULL,
                        selected_backend TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE SET NULL
                    );
                    """
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("v1_core_adaptive", utc_now_iso()),
                )

            if "v2_auth_misconceptions_challenges_bkt" not in applied:
                cols = {
                    str(r["name"])
                    for r in conn.execute("PRAGMA table_info(concept_mastery)").fetchall()
                }
                if "bkt_mastery" not in cols:
                    conn.execute(
                        "ALTER TABLE concept_mastery ADD COLUMN bkt_mastery REAL NOT NULL DEFAULT 0.15"
                    )

                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        user_id TEXT PRIMARY KEY,
                        username TEXT NOT NULL UNIQUE,
                        email TEXT UNIQUE,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL DEFAULT 'learner',
                        learner_id TEXT NOT NULL UNIQUE,
                        created_at TEXT NOT NULL,
                        last_login_at TEXT,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS learning_sessions (
                        session_id TEXT PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        learner_id TEXT NOT NULL,
                        started_at TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        revoked INTEGER NOT NULL DEFAULT 0,
                        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS challenges (
                        challenge_id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        concept_id TEXT NOT NULL,
                        difficulty INTEGER NOT NULL,
                        category TEXT NOT NULL,
                        task_type TEXT NOT NULL,
                        prompt TEXT NOT NULL,
                        summary_json TEXT NOT NULL,
                        reference_circuit_json TEXT,
                        correct_option_index INTEGER,
                        verification_json TEXT NOT NULL,
                        validation_report_json TEXT NOT NULL,
                        created_for_learner_id TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (created_for_learner_id) REFERENCES learners(learner_id) ON DELETE SET NULL
                    );

                    CREATE TABLE IF NOT EXISTS misconceptions (
                        misconception_id TEXT PRIMARY KEY,
                        learner_id TEXT NOT NULL,
                        attempt_id TEXT,
                        task_id TEXT,
                        concept_id TEXT NOT NULL,
                        misconception_code TEXT NOT NULL,
                        title TEXT NOT NULL,
                        description TEXT NOT NULL,
                        confidence REAL NOT NULL,
                        evidence_json TEXT NOT NULL,
                        corrective_explanation TEXT NOT NULL,
                        recommended_action TEXT NOT NULL,
                        recommended_task_id TEXT,
                        resolved INTEGER NOT NULL DEFAULT 0,
                        detected_at TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_misconceptions_learner
                        ON misconceptions (learner_id, concept_id, resolved);

                    CREATE TABLE IF NOT EXISTS ai_interactions (
                        interaction_id TEXT PRIMARY KEY,
                        learner_id TEXT,
                        interaction_type TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        prompt_summary TEXT NOT NULL,
                        response_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE SET NULL
                    );
                    """
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("v2_auth_misconceptions_challenges_bkt", utc_now_iso()),
                )

            if "v3_lessons_hints_hidden_tests" not in applied:
                att_cols = {
                    str(r["name"])
                    for r in conn.execute("PRAGMA table_info(attempt_logs)").fetchall()
                }
                if "diagnosis_status" not in att_cols:
                    conn.execute(
                        "ALTER TABLE attempt_logs ADD COLUMN diagnosis_status TEXT NOT NULL DEFAULT 'passed'"
                    )

                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS lesson_progress (
                        learner_id TEXT NOT NULL,
                        lesson_id TEXT NOT NULL,
                        concept_id TEXT NOT NULL,
                        completed_stages_json TEXT NOT NULL,
                        quiz_score REAL,
                        completed INTEGER NOT NULL DEFAULT 0,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (learner_id, lesson_id),
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS hint_usage_logs (
                        hint_log_id TEXT PRIMARY KEY,
                        learner_id TEXT NOT NULL,
                        task_id TEXT NOT NULL,
                        hint_level INTEGER NOT NULL,
                        requested_at TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_hint_usage_learner_task
                        ON hint_usage_logs (learner_id, task_id);
                    """
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("v3_lessons_hints_hidden_tests", utc_now_iso()),
                )

            if "v4_role_invites_and_ownership" not in applied:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS role_invites (
                        invite_id TEXT PRIMARY KEY,
                        code_hash TEXT NOT NULL UNIQUE,
                        role TEXT NOT NULL,
                        created_by TEXT,
                        max_uses INTEGER NOT NULL DEFAULT 1,
                        used_count INTEGER NOT NULL DEFAULT 0,
                        expires_at TEXT NOT NULL,
                        revoked INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_role_invites_hash
                        ON role_invites (code_hash);
                    """
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("v4_role_invites_and_ownership", utc_now_iso()),
                )

            if "v5_consent_and_research_telemetry" not in applied:
                att_cols_v5 = {
                    str(r["name"])
                    for r in conn.execute("PRAGMA table_info(attempt_logs)").fetchall()
                }
                if "assessment_phase" not in att_cols_v5:
                    conn.execute(
                        "ALTER TABLE attempt_logs ADD COLUMN assessment_phase TEXT NOT NULL DEFAULT 'practice'"
                    )

                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS participant_governance (
                        learner_id TEXT PRIMARY KEY,
                        cohort_type TEXT NOT NULL DEFAULT 'developer_test',
                        study_condition TEXT,
                        consent_status TEXT NOT NULL DEFAULT 'not_requested',
                        consent_version TEXT,
                        consent_timestamp TEXT,
                        evaluation_participation INTEGER NOT NULL DEFAULT 0,
                        withdrawn_at TEXT,
                        retention_policy TEXT NOT NULL DEFAULT 'standard_90d',
                        pseudonym_id TEXT NOT NULL UNIQUE,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS development_ai_events (
                        event_id TEXT PRIMARY KEY,
                        learner_id TEXT,
                        event_type TEXT NOT NULL,
                        task_id TEXT,
                        circuit_id TEXT,
                        ai_diagnosis_category TEXT,
                        diagnosis_ground_truth TEXT,
                        diagnosis_correct INTEGER,
                        repair_strategy TEXT,
                        repair_status TEXT,
                        circuit_equivalent INTEGER,
                        task_correct INTEGER,
                        verified INTEGER,
                        repair_iterations INTEGER,
                        gate_count_before INTEGER,
                        gate_count_after INTEGER,
                        depth_before INTEGER,
                        depth_after INTEGER,
                        cnot_count_before INTEGER,
                        cnot_count_after INTEGER,
                        state_fidelity REAL,
                        measurement_tvd REAL,
                        execution_outcome TEXT NOT NULL DEFAULT 'success',
                        backend TEXT,
                        runtime_ms REAL,
                        provider TEXT,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (learner_id) REFERENCES learners(learner_id) ON DELETE CASCADE
                    );

                    CREATE INDEX IF NOT EXISTS idx_dev_ai_events_learner_time
                        ON development_ai_events (learner_id, created_at);

                    CREATE TABLE IF NOT EXISTS imported_research_datasets (
                        dataset_id TEXT PRIMARY KEY,
                        dataset_version TEXT NOT NULL,
                        schema_version TEXT NOT NULL,
                        cohort_type TEXT NOT NULL,
                        exported_at TEXT NOT NULL,
                        imported_at TEXT NOT NULL,
                        checksum_sha256 TEXT NOT NULL,
                        learning_event_count INTEGER NOT NULL,
                        development_event_count INTEGER NOT NULL,
                        metadata_json TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS imported_learning_events (
                        dataset_id TEXT NOT NULL,
                        event_id TEXT NOT NULL,
                        participant_id TEXT NOT NULL,
                        cohort_type TEXT NOT NULL,
                        study_condition TEXT,
                        event_phase TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        PRIMARY KEY (dataset_id, event_id),
                        FOREIGN KEY (dataset_id) REFERENCES imported_research_datasets(dataset_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS imported_development_events (
                        dataset_id TEXT NOT NULL,
                        event_id TEXT NOT NULL,
                        participant_id TEXT,
                        cohort_type TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        PRIMARY KEY (dataset_id, event_id),
                        FOREIGN KEY (dataset_id) REFERENCES imported_research_datasets(dataset_id) ON DELETE CASCADE
                    );
                    """
                )

                # Backfill non-enrolled governance defaults for any pre-existing learners (never silently opt in)
                existing_learners = conn.execute("SELECT learner_id FROM learners").fetchall()
                backfill_ts = utc_now_iso()
                for lr in existing_learners:
                    lid = str(lr["learner_id"])
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO participant_governance (
                            learner_id, cohort_type, study_condition, consent_status, consent_version,
                            consent_timestamp, evaluation_participation, withdrawn_at, retention_policy,
                            pseudonym_id, updated_at
                        ) VALUES (?, 'developer_test', NULL, 'not_requested', NULL, NULL, 0, NULL, 'standard_90d', ?, ?)
                        """,
                        (lid, compute_pseudonym_id(lid), backfill_ts),
                    )

                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("v5_consent_and_research_telemetry", utc_now_iso()),
                )

            if "v6_automated_research_retention" not in applied:
                gov_cols = {
                    str(r["name"])
                    for r in conn.execute("PRAGMA table_info(participant_governance)").fetchall()
                }
                if "research_expired_at" not in gov_cols:
                    conn.execute("ALTER TABLE participant_governance ADD COLUMN research_expired_at TEXT")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS retention_cleanup_logs (
                        cleanup_id TEXT PRIMARY KEY,
                        executed_at TEXT NOT NULL,
                        as_of_timestamp TEXT NOT NULL,
                        policy_applied TEXT NOT NULL,
                        affected_participants INTEGER NOT NULL DEFAULT 0,
                        affected_records INTEGER NOT NULL DEFAULT 0,
                        skipped_unknown_policy INTEGER NOT NULL DEFAULT 0,
                        dry_run INTEGER NOT NULL,
                        status TEXT NOT NULL,
                        details_json TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_retention_logs_executed_at
                        ON retention_cleanup_logs (executed_at DESC)
                    """
                )
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    ("v6_automated_research_retention", utc_now_iso()),
                )

    def _insert_learner_rows(
        self,
        conn: sqlite3.Connection,
        *,
        learner_id: str,
        display_name: str,
        email: str | None,
        experience_level: ExperienceLevel,
        learning_goal: str | None,
        now: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO learners (learner_id, display_name, email, experience_level, learning_goal, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (learner_id, display_name, email, experience_level, learning_goal, now, now),
        )
        for concept in CONCEPTS:
            conn.execute(
                """
                INSERT INTO concept_mastery (
                    learner_id, concept_id, mastery_score, status, confidence, bkt_mastery,
                    attempt_count, success_count, consecutive_successes,
                    consecutive_failures, last_practiced_at, rule_breakdown_json, updated_at
                ) VALUES (?, ?, 0.0, 'unseen', 0.0, 0.15, 0, 0, 0, 0, NULL, NULL, ?)
                """,
                (learner_id, concept.concept_id, now),
            )
        conn.execute(
            """
            INSERT OR IGNORE INTO participant_governance (
                learner_id, cohort_type, study_condition, consent_status, consent_version,
                consent_timestamp, evaluation_participation, withdrawn_at, retention_policy,
                pseudonym_id, updated_at
            ) VALUES (?, 'developer_test', NULL, 'not_requested', NULL, NULL, 0, NULL, 'standard_90d', ?, ?)
            """,
            (learner_id, compute_pseudonym_id(learner_id), now),
        )

    def create_learner(self, request: CreateLearnerRequest) -> LearnerProfileResponse:
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (request.learner_id,),
            ).fetchone()
            if existing is not None:
                raise PlatformError(
                    "conflict",
                    f"Learner '{request.learner_id}' already exists.",
                    status_code=409,
                )
            self._insert_learner_rows(
                conn,
                learner_id=request.learner_id,
                display_name=request.display_name,
                email=request.email,
                experience_level=request.experience_level,
                learning_goal=request.learning_goal,
                now=now,
            )
        return self.get_learner_profile(request.learner_id)

    def _consume_invite_if_required(
        self,
        conn: sqlite3.Connection,
        *,
        role: str,
        invite_code: str | None,
    ) -> None:
        if role == "learner":
            return
        code = (invite_code or "").strip()
        if not code:
            raise PlatformError(
                "syntax",
                f"A valid invite code is required to register with privileged role '{role}'.",
                status_code=403,
            )
        if verify_env_invite_code(code, role):
            return

        code_digest = hash_invite_code(code)
        invite_row = conn.execute(
            "SELECT * FROM role_invites WHERE code_hash = ?",
            (code_digest,),
        ).fetchone()
        if invite_row is None:
            raise PlatformError("syntax", "Invalid invite code for privileged role registration.", status_code=403)
        if int(invite_row["revoked"]) != 0 or str(invite_row["role"]) != role:
            raise PlatformError("syntax", "Invite code is revoked or does not grant the requested role.", status_code=403)
        if int(invite_row["used_count"]) >= int(invite_row["max_uses"]):
            raise PlatformError("syntax", "Invite code has reached its maximum number of uses.", status_code=403)
        expires_dt = parse_iso_timestamp(str(invite_row["expires_at"]))
        if datetime.now(timezone.utc) > expires_dt:
            raise PlatformError("syntax", "Invite code has expired.", status_code=403)

        conn.execute(
            "UPDATE role_invites SET used_count = used_count + 1 WHERE invite_id = ?",
            (str(invite_row["invite_id"]),),
        )

    def register_user(self, request: RegisterRequest) -> AuthResponse:
        now = utc_now_iso()
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        session_id = f"ses_{uuid.uuid4().hex[:12]}"
        learner_id = request.username.lower()
        if learner_id == get_demo_learner_id().lower():
            raise PlatformError(
                "conflict",
                f"Username '{learner_id}' is reserved for demo mode.",
                status_code=409,
            )
        pw_hash = hash_password(request.password)

        with self._connect() as conn:
            self._consume_invite_if_required(
                conn,
                role=request.role,
                invite_code=request.invite_code,
            )
            dup_user = conn.execute(
                "SELECT user_id FROM users WHERE username = ? OR (email IS NOT NULL AND email = ?)",
                (request.username, request.email),
            ).fetchone()
            if dup_user is not None:
                raise PlatformError("conflict", "Username or email is already registered.", status_code=409)

            existing_learner = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if existing_learner is None:
                self._insert_learner_rows(
                    conn,
                    learner_id=learner_id,
                    display_name=request.display_name,
                    email=request.email,
                    experience_level=request.experience_level,
                    learning_goal=request.learning_goal,
                    now=now,
                )

            conn.execute(
                """
                INSERT INTO users (user_id, username, email, password_hash, role, learner_id, created_at, last_login_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, request.username, request.email, pw_hash, request.role, learner_id, now, now),
            )
            token, expires_at = create_access_token(
                session_id=session_id,
                user_id=user_id,
                learner_id=learner_id,
                role=request.role,
            )
            conn.execute(
                """
                INSERT INTO learning_sessions (session_id, user_id, learner_id, started_at, expires_at, revoked)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (session_id, user_id, learner_id, now, expires_at),
            )

        profile = self.get_learner_profile(learner_id)
        user_info = AuthUserInfo(
            user_id=user_id,
            username=request.username,
            email=request.email,
            role=request.role,
            learner_id=learner_id,
            created_at=now,
            last_login_at=now,
        )
        return AuthResponse(
            access_token=token,
            expires_at=expires_at,
            user=user_info,
            profile=profile,
        )

    def authenticate_user(self, request: LoginRequest) -> AuthResponse:
        now = utc_now_iso()
        session_id = f"ses_{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE username = ? OR email = ?",
                (request.username_or_email, request.username_or_email),
            ).fetchone()
            if row is None or not verify_password(request.password, str(row["password_hash"])):
                raise PlatformError("syntax", "Invalid username/email or password.", status_code=401)

            user_id = str(row["user_id"])
            learner_id = str(row["learner_id"])
            role = cast(Literal["learner", "instructor", "researcher", "admin"], str(row["role"]))
            token, expires_at = create_access_token(
                session_id=session_id,
                user_id=user_id,
                learner_id=learner_id,
                role=role,
            )
            conn.execute("UPDATE users SET last_login_at = ? WHERE user_id = ?", (now, user_id))
            conn.execute(
                """
                INSERT INTO learning_sessions (session_id, user_id, learner_id, started_at, expires_at, revoked)
                VALUES (?, ?, ?, ?, ?, 0)
                """,
                (session_id, user_id, learner_id, now, expires_at),
            )

        profile = self.get_learner_profile(learner_id)
        user_info = AuthUserInfo(
            user_id=user_id,
            username=str(row["username"]),
            email=cast(str | None, row["email"]),
            role=role,
            learner_id=learner_id,
            created_at=str(row["created_at"]),
            last_login_at=now,
        )
        return AuthResponse(
            access_token=token,
            expires_at=expires_at,
            user=user_info,
            profile=profile,
        )

    def get_user_from_token(self, token: str) -> AuthUserInfo:
        claims = decode_access_token(token)
        session_id = str(claims.get("sid", ""))
        user_id = str(claims.get("sub", ""))
        with self._connect() as conn:
            ses = conn.execute(
                "SELECT revoked FROM learning_sessions WHERE session_id = ? AND user_id = ?",
                (session_id, user_id),
            ).fetchone()
            if ses is None or int(ses["revoked"]) != 0:
                raise PlatformError("syntax", "Session has been revoked or does not exist.", status_code=401)
            row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if row is None:
                raise PlatformError("not_found", "User account no longer exists.", status_code=404)
        return AuthUserInfo(
            user_id=str(row["user_id"]),
            username=str(row["username"]),
            email=cast(str | None, row["email"]),
            role=cast(Literal["learner", "instructor", "researcher", "admin"], str(row["role"])),
            learner_id=str(row["learner_id"]),
            created_at=str(row["created_at"]),
            last_login_at=cast(str | None, row["last_login_at"]),
        )

    def revoke_session_from_token(self, token: str) -> None:
        claims = decode_access_token(token)
        session_id = str(claims.get("sid", ""))
        with self._connect() as conn:
            conn.execute(
                "UPDATE learning_sessions SET revoked = 1 WHERE session_id = ?",
                (session_id,),
            )

    def delete_learner(self, learner_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM ai_interactions WHERE learner_id = ?", (learner_id,))
            conn.execute("DELETE FROM workspaces WHERE learner_id = ?", (learner_id,))
            cursor = conn.execute("DELETE FROM learners WHERE learner_id = ?", (learner_id,))
            if cursor.rowcount == 0:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)

    def list_learners(self) -> list[LearnerSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT l.learner_id, l.display_name, l.experience_level, l.learning_goal,
                       l.created_at, l.updated_at,
                       COALESCE(AVG(cm.mastery_score), 0.0) AS overall_mastery,
                       COALESCE(SUM(CASE WHEN cm.status = 'mastered' THEN 1 ELSE 0 END), 0) AS mastered_concepts,
                       (SELECT COUNT(*) FROM attempt_logs al WHERE al.learner_id = l.learner_id) AS total_attempts,
                       (SELECT COUNT(DISTINCT al.task_id) FROM attempt_logs al WHERE al.learner_id = l.learner_id AND al.passed = 1) AS completed_challenges,
                       (SELECT COUNT(*) FROM lesson_progress lp WHERE lp.learner_id = l.learner_id AND lp.completed = 1) AS completed_lessons,
                       (SELECT COALESCE(AVG(al.passed), 0.0) FROM attempt_logs al WHERE al.learner_id = l.learner_id) AS accuracy
                FROM learners l
                LEFT JOIN concept_mastery cm ON l.learner_id = cm.learner_id
                GROUP BY l.learner_id
                ORDER BY l.updated_at DESC, l.learner_id ASC
                """
            ).fetchall()
        total_concepts = len(CONCEPTS)
        return [
            LearnerSummary(
                learner_id=str(r["learner_id"]),
                display_name=str(r["display_name"]),
                experience_level=cast(ExperienceLevel, str(r["experience_level"])),
                learning_goal=cast(str | None, r["learning_goal"]),
                overall_mastery=round(float(r["overall_mastery"]), 4),
                overall_mastery_percent=round(float(r["overall_mastery"]) * 100),
                mastered_concepts=int(r["mastered_concepts"]),
                total_concepts=total_concepts,
                total_attempts=int(r["total_attempts"]),
                completed_challenges=int(r["completed_challenges"]),
                completed_lessons=int(r["completed_lessons"]),
                accuracy=round(float(r["accuracy"]), 4),
                created_at=str(r["created_at"]),
                updated_at=str(r["updated_at"]),
            )
            for r in rows
        ]

    def get_concept_mastery_states(self, learner_id: str) -> list[ConceptMasteryState]:
        with self._connect() as conn:
            learner_row = conn.execute(
                "SELECT learner_id, created_at FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if learner_row is None:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)

            rows = conn.execute(
                "SELECT * FROM concept_mastery WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()
            row_by_id = {str(r["concept_id"]): r for r in rows}

            dur_rows = conn.execute(
                """
                SELECT primary_concept_id, AVG(duration_seconds) AS avg_dur, SUM(hints_used) AS sum_hints
                FROM attempt_logs WHERE learner_id = ?
                GROUP BY primary_concept_id
                """,
                (learner_id,),
            ).fetchall()
            dur_by_concept = {
                str(r["primary_concept_id"]): (float(r["avg_dur"] or 0.0), int(r["sum_hints"] or 0))
                for r in dur_rows
            }

            for concept in CONCEPTS:
                if concept.concept_id not in row_by_id:
                    now = str(learner_row["created_at"])
                    conn.execute(
                        """
                        INSERT INTO concept_mastery (
                            learner_id, concept_id, mastery_score, status, confidence, bkt_mastery,
                            attempt_count, success_count, consecutive_successes,
                            consecutive_failures, last_practiced_at, rule_breakdown_json, updated_at
                        ) VALUES (?, ?, 0.0, 'unseen', 0.0, 0.15, 0, 0, 0, 0, NULL, NULL, ?)
                        """,
                        (learner_id, concept.concept_id, now),
                    )
            if len(row_by_id) < len(CONCEPTS):
                rows = conn.execute(
                    "SELECT * FROM concept_mastery WHERE learner_id = ?",
                    (learner_id,),
                ).fetchall()
                row_by_id = {str(r["concept_id"]): r for r in rows}

        states: list[ConceptMasteryState] = []
        for concept in CONCEPTS:
            row = row_by_id[concept.concept_id]
            breakdown_raw = row["rule_breakdown_json"]
            breakdown = (
                MasteryRuleBreakdown.model_validate_json(str(breakdown_raw))
                if breakdown_raw
                else None
            )
            m_score = float(row["mastery_score"])
            att_count = int(row["attempt_count"])
            consec_fail = int(row["consecutive_failures"])
            avg_dur, sum_hints = dur_by_concept.get(concept.concept_id, (0.0, 0))
            rec_tier = recommend_difficulty_tier(
                m_score,
                att_count,
                consec_fail,
                avg_duration_seconds=avg_dur,
                recent_hints=sum_hints,
            )
            states.append(
                ConceptMasteryState(
                    concept_id=concept.concept_id,
                    concept_name=concept.name,
                    level=concept.level,
                    prerequisites=list(concept.prerequisites),
                    prerequisites_met=True,
                    mastery_score=m_score,
                    mastery_percent=round(m_score * 100),
                    status_label=status_display_label(m_score, att_count),
                    status=cast(MasteryStatus, str(row["status"])),
                    confidence=float(row["confidence"]),
                    bkt_mastery=float(row["bkt_mastery"]),
                    attempt_count=att_count,
                    success_count=int(row["success_count"]),
                    consecutive_successes=int(row["consecutive_successes"]),
                    consecutive_failures=consec_fail,
                    recommended_difficulty_tier=rec_tier,
                    last_practiced_at=cast(str | None, row["last_practiced_at"]),
                    updated_at=str(row["updated_at"]),
                    rule_breakdown=breakdown,
                )
            )
        return _refresh_prerequisites_met(states)

    def get_learner_profile(self, learner_id: str) -> LearnerProfileResponse:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if row is None:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)
            stats = conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       COUNT(DISTINCT CASE WHEN passed = 1 THEN task_id END) AS completed,
                       COALESCE(AVG(passed), 0.0) AS acc,
                       COALESCE(SUM(duration_seconds), 0.0) AS total_time,
                       COALESCE(SUM(hints_used), 0) AS total_hints
                FROM attempt_logs WHERE learner_id = ?
                """,
                (learner_id,),
            ).fetchone()
            lesson_cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM lesson_progress WHERE learner_id = ? AND completed = 1",
                (learner_id,),
            ).fetchone()
        states = self.get_concept_mastery_states(learner_id)
        overall_mastery = round(sum(s.mastery_score for s in states) / max(1, len(states)), 4)
        mastered_count = sum(1 for s in states if s.status == "mastered")
        return LearnerProfileResponse(
            learner_id=str(row["learner_id"]),
            display_name=str(row["display_name"]),
            email=cast(str | None, row["email"]),
            experience_level=cast(ExperienceLevel, str(row["experience_level"])),
            learning_goal=cast(str | None, row["learning_goal"]),
            overall_mastery=overall_mastery,
            overall_mastery_percent=round(overall_mastery * 100),
            mastered_concepts=mastered_count,
            total_concepts=len(CONCEPTS_BY_ID),
            total_attempts=int(stats["cnt"]) if stats else 0,
            completed_challenges=int(stats["completed"]) if stats else 0,
            completed_lessons=int(lesson_cnt_row["cnt"]) if lesson_cnt_row else 0,
            accuracy=round(float(stats["acc"]), 4) if stats else 0.0,
            total_time_seconds=round(float(stats["total_time"]), 2) if stats else 0.0,
            total_hints_used=int(stats["total_hints"]) if stats else 0,
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            concept_mastery=states,
        )

    # --- Lesson Progress & Progressive Hint Logs ---

    def get_lesson_progress_map(self, learner_id: str) -> dict[str, LessonProgressState]:
        with self._connect() as conn:
            learner_row = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if learner_row is None:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)
            rows = conn.execute(
                "SELECT * FROM lesson_progress WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()
        row_by_lid = {str(r["lesson_id"]): r for r in rows}
        out: dict[str, LessonProgressState] = {}
        for lesson in LESSONS:
            r = row_by_lid.get(lesson.lesson_id)
            if r is None:
                out[lesson.lesson_id] = LessonProgressState(
                    lesson_id=lesson.lesson_id,
                    concept_id=lesson.concept_id,
                    title=lesson.title,
                    difficulty_tier=lesson.difficulty_tier,
                )
            else:
                stages = cast(list[LessonStage], json.loads(str(r["completed_stages_json"])))
                out[lesson.lesson_id] = LessonProgressState(
                    lesson_id=lesson.lesson_id,
                    concept_id=lesson.concept_id,
                    title=lesson.title,
                    difficulty_tier=lesson.difficulty_tier,
                    completed_stages=stages,
                    quiz_score=cast(float | None, r["quiz_score"]),
                    completed=bool(r["completed"]),
                    updated_at=str(r["updated_at"]),
                )
        return out

    def upsert_lesson_progress(
        self,
        *,
        learner_id: str,
        lesson_id: str,
        stage: LessonStage,
        quiz_score: float | None,
    ) -> LessonProgressState:
        lesson = LESSONS_BY_ID.get(lesson_id)
        if lesson is None:
            raise PlatformError("not_found", f"Lesson '{lesson_id}' not found.", status_code=404)
        now = utc_now_iso()
        existing_map = self.get_lesson_progress_map(learner_id)
        cur = existing_map[lesson_id]
        stages = list(cur.completed_stages)
        if stage not in stages:
            stages.append(stage)
        final_quiz = quiz_score if quiz_score is not None else cur.quiz_score
        all_required = {"explanation", "math", "visualization", "circuit", "quiz"}
        completed = bool(cur.completed or all_required.issubset(set(stages)) or stage == "practice")

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lesson_progress (
                    learner_id, lesson_id, concept_id, completed_stages_json, quiz_score, completed, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (learner_id, lesson_id) DO UPDATE SET
                    completed_stages_json = excluded.completed_stages_json,
                    quiz_score = excluded.quiz_score,
                    completed = excluded.completed,
                    updated_at = excluded.updated_at
                """,
                (
                    learner_id,
                    lesson_id,
                    lesson.concept_id,
                    json.dumps(stages),
                    final_quiz,
                    1 if completed else 0,
                    now,
                ),
            )
            conn.execute("UPDATE learners SET updated_at = ? WHERE learner_id = ?", (now, learner_id))

        return LessonProgressState(
            lesson_id=lesson_id,
            concept_id=lesson.concept_id,
            title=lesson.title,
            difficulty_tier=lesson.difficulty_tier,
            completed_stages=stages,
            quiz_score=final_quiz,
            completed=completed,
            updated_at=now,
        )

    def record_hint_request(self, *, learner_id: str, task_id: str, hint_level: int) -> int:
        now = utc_now_iso()
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if exists is None:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)
            conn.execute(
                """
                INSERT INTO hint_usage_logs (hint_log_id, learner_id, task_id, hint_level, requested_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (f"hnt_{uuid.uuid4().hex[:12]}", learner_id, task_id, hint_level, now),
            )
            row = conn.execute(
                "SELECT MAX(hint_level) AS max_lvl, COUNT(*) AS cnt FROM hint_usage_logs WHERE learner_id = ? AND task_id = ?",
                (learner_id, task_id),
            ).fetchone()
        return int(max(row["max_lvl"] or 0, row["cnt"] or 0)) if row else hint_level

    def get_max_hint_level_used(self, learner_id: str, task_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(hint_level), 0) AS max_lvl FROM hint_usage_logs WHERE learner_id = ? AND task_id = ?",
                (learner_id, task_id),
            ).fetchone()
        return int(row["max_lvl"]) if row else 0

    def record_attempt(
        self,
        *,
        attempt_id: str | None = None,
        learner_id: str,
        task_id: str,
        primary_concept_id: str,
        concept_ids: list[str],
        submitted_at: str,
        evaluation: EvaluationFeedback,
        hints_used: int,
        duration_seconds: float,
        circuit: Circuit | None,
        updated_states: list[ConceptMasteryState],
        mastery_before: dict[str, float],
        mastery_after: dict[str, float],
        mastery_traces: list[MasteryRuleTrace],
        diagnosis_status: DiagnosisStatus = "passed",
        misconceptions: list[MisconceptionDiagnosis] | None = None,
        assessment_phase: AssessmentPhase = "practice",
    ) -> AttemptRecord:
        att_id = attempt_id or f"att_{uuid.uuid4().hex[:12]}"
        circuit_json = circuit.model_dump_json() if circuit is not None else None
        eval_json = evaluation.model_dump_json()
        traces_json = json.dumps([t.model_dump(mode="json") for t in mastery_traces])
        mis_list = misconceptions or []

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO attempt_logs (
                    attempt_id, learner_id, task_id, primary_concept_id, concept_ids_json,
                    submitted_at, passed, score, hints_used, duration_seconds, submission_type,
                    circuit_json, evaluation_json, mastery_before_json, mastery_after_json,
                    mastery_traces_json, diagnosis_status, assessment_phase
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    att_id,
                    learner_id,
                    task_id,
                    primary_concept_id,
                    json.dumps(concept_ids),
                    submitted_at,
                    1 if evaluation.passed else 0,
                    evaluation.score,
                    hints_used,
                    duration_seconds,
                    evaluation.submission_type,
                    circuit_json,
                    eval_json,
                    json.dumps(mastery_before),
                    json.dumps(mastery_after),
                    traces_json,
                    diagnosis_status,
                    assessment_phase,
                ),
            )
            for state in updated_states:
                breakdown_json = (
                    state.rule_breakdown.model_dump_json()
                    if state.rule_breakdown is not None
                    else None
                )
                conn.execute(
                    """
                    UPDATE concept_mastery
                    SET mastery_score = ?, status = ?, confidence = ?, bkt_mastery = ?,
                        attempt_count = ?, success_count = ?,
                        consecutive_successes = ?, consecutive_failures = ?,
                        last_practiced_at = ?, rule_breakdown_json = ?, updated_at = ?
                    WHERE learner_id = ? AND concept_id = ?
                    """,
                    (
                        state.mastery_score,
                        state.status,
                        state.confidence,
                        state.bkt_mastery,
                        state.attempt_count,
                        state.success_count,
                        state.consecutive_successes,
                        state.consecutive_failures,
                        state.last_practiced_at,
                        breakdown_json,
                        state.updated_at,
                        learner_id,
                        state.concept_id,
                    ),
                )

            if evaluation.passed:
                conn.execute(
                    "UPDATE misconceptions SET resolved = 1 WHERE learner_id = ? AND concept_id = ? AND resolved = 0",
                    (learner_id, primary_concept_id),
                )
            for mis in mis_list:
                mis_id = mis.misconception_id or f"mis_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO misconceptions (
                        misconception_id, learner_id, attempt_id, task_id, concept_id,
                        misconception_code, title, description, confidence, evidence_json,
                        corrective_explanation, recommended_action, recommended_task_id,
                        resolved, detected_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mis_id,
                        learner_id,
                        att_id,
                        task_id,
                        mis.concept_id,
                        mis.misconception_code,
                        mis.title,
                        mis.description,
                        mis.confidence,
                        json.dumps(mis.evidence),
                        mis.corrective_explanation,
                        mis.recommended_action,
                        mis.recommended_task_id,
                        1 if mis.resolved else 0,
                        mis.detected_at or submitted_at,
                    ),
                )

            conn.execute(
                "UPDATE learners SET updated_at = ? WHERE learner_id = ?",
                (submitted_at, learner_id),
            )

        return AttemptRecord(
            attempt_id=att_id,
            learner_id=learner_id,
            task_id=task_id,
            primary_concept_id=primary_concept_id,
            concept_ids=concept_ids,
            submitted_at=submitted_at,
            passed=evaluation.passed,
            score=evaluation.score,
            hints_used=hints_used,
            duration_seconds=duration_seconds,
            submission_type=evaluation.submission_type,
            evaluation=evaluation,
            mastery_before=mastery_before,
            mastery_after=mastery_after,
            mastery_traces=mastery_traces,
            diagnosis_status=diagnosis_status,
            misconceptions=mis_list,
            assessment_phase=assessment_phase,
        )

    def get_attempts(self, learner_id: str, limit: int = 100) -> list[AttemptRecord]:
        with self._connect() as conn:
            learner_row = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if learner_row is None:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)

            rows = conn.execute(
                """
                SELECT * FROM attempt_logs
                WHERE learner_id = ?
                ORDER BY submitted_at ASC, rowid ASC
                LIMIT ?
                """,
                (learner_id, limit),
            ).fetchall()

            mis_rows = conn.execute(
                "SELECT * FROM misconceptions WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()

        mis_by_attempt: dict[str, list[MisconceptionDiagnosis]] = {}
        for mr in mis_rows:
            aid = str(mr["attempt_id"] or "")
            mis_by_attempt.setdefault(aid, []).append(self._row_to_misconception(mr))

        records: list[AttemptRecord] = []
        for row in rows:
            aid = str(row["attempt_id"])
            traces_raw = json.loads(str(row["mastery_traces_json"]))
            sub_raw = str(row["submission_type"])
            sub_type: Literal["circuit", "code", "assessment"] = (
                "circuit"
                if sub_raw == "circuit"
                else ("code" if sub_raw == "code" else "assessment")
            )
            diag_raw = str(row["diagnosis_status"]) if "diagnosis_status" in row.keys() else ("passed" if bool(row["passed"]) else "insufficient_evidence")
            diag_status: DiagnosisStatus = (
                "passed"
                if diag_raw == "passed"
                else ("confirmed_misconception" if diag_raw == "confirmed_misconception" else "insufficient_evidence")
            )
            phase_raw = str(row["assessment_phase"]) if "assessment_phase" in row.keys() else "practice"
            att_phase: AssessmentPhase = (
                "pre_test"
                if phase_raw == "pre_test"
                else (
                    "post_test"
                    if phase_raw == "post_test"
                    else ("delayed_retention" if phase_raw == "delayed_retention" else "practice")
                )
            )
            records.append(
                AttemptRecord(
                    attempt_id=aid,
                    learner_id=str(row["learner_id"]),
                    task_id=str(row["task_id"]),
                    primary_concept_id=str(row["primary_concept_id"]),
                    concept_ids=cast(list[str], json.loads(str(row["concept_ids_json"]))),
                    submitted_at=str(row["submitted_at"]),
                    passed=bool(row["passed"]),
                    score=float(row["score"]),
                    hints_used=int(row["hints_used"]),
                    duration_seconds=float(row["duration_seconds"]),
                    submission_type=sub_type,
                    evaluation=EvaluationFeedback.model_validate_json(str(row["evaluation_json"])),
                    mastery_before=cast(dict[str, float], json.loads(str(row["mastery_before_json"]))),
                    mastery_after=cast(dict[str, float], json.loads(str(row["mastery_after_json"]))),
                    mastery_traces=[MasteryRuleTrace.model_validate(item) for item in traces_raw],
                    diagnosis_status=diag_status,
                    misconceptions=mis_by_attempt.get(aid, []),
                    assessment_phase=att_phase,
                )
            )
        return records

    def _row_to_misconception(self, row: sqlite3.Row) -> MisconceptionDiagnosis:
        return MisconceptionDiagnosis(
            misconception_id=str(row["misconception_id"]),
            learner_id=str(row["learner_id"]),
            attempt_id=cast(str | None, row["attempt_id"]),
            task_id=cast(str | None, row["task_id"]),
            concept_id=str(row["concept_id"]),
            misconception_code=str(row["misconception_code"]),
            title=str(row["title"]),
            description=str(row["description"]),
            confidence=float(row["confidence"]),
            evidence=cast(dict[str, Any], json.loads(str(row["evidence_json"]))),
            corrective_explanation=str(row["corrective_explanation"]),
            recommended_action=str(row["recommended_action"]),
            recommended_task_id=cast(str | None, row["recommended_task_id"]),
            resolved=bool(row["resolved"]),
            detected_at=str(row["detected_at"]),
        )

    def get_misconceptions(
        self,
        learner_id: str,
        *,
        include_resolved: bool = True,
    ) -> list[MisconceptionDiagnosis]:
        with self._connect() as conn:
            learner_row = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if learner_row is None:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)
            if include_resolved:
                rows = conn.execute(
                    "SELECT * FROM misconceptions WHERE learner_id = ? ORDER BY detected_at DESC, rowid DESC",
                    (learner_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM misconceptions WHERE learner_id = ? AND resolved = 0 ORDER BY detected_at DESC, rowid DESC",
                    (learner_id,),
                ).fetchall()
        return [self._row_to_misconception(r) for r in rows]

    def save_generated_challenge(
        self,
        record: GeneratedChallengeRecord,
        internal_spec: InternalTaskSpec,
    ) -> None:
        ver = internal_spec.verification
        ver_payload: dict[str, Any] = {
            "target_state_wire": (
                {k: [float(v.real), float(v.imag)] for k, v in ver.target_state_wire.items()}
                if ver.target_state_wire is not None
                else None
            ),
            "target_probs_wire": dict(ver.target_probs_wire) if ver.target_probs_wire is not None else None,
            "num_qubits": ver.num_qubits,
            "require_measurement": ver.require_measurement,
            "required_gates": list(ver.required_gates),
            "forbidden_gates": list(ver.forbidden_gates),
            "min_gates": ver.min_gates,
            "max_gates": ver.max_gates,
            "max_cnots": ver.max_cnots,
            "max_depth": ver.max_depth,
            "correct_option_index": ver.correct_option_index,
            "distractor_misconceptions": [list(pair) for pair in ver.distractor_misconceptions],
            "solution_explanation": ver.solution_explanation,
            "reference_circuit": (
                ver.reference_circuit.model_dump(mode="json") if ver.reference_circuit is not None else None
            ),
            "test_cases": [
                {
                    "case_id": tc.case_id,
                    "name": tc.name,
                    "visibility": tc.visibility,
                    "description": tc.description,
                    "initial_gates": [g.model_dump(mode="json") for g in tc.initial_gates],
                    "target_state_wire": (
                        {k: [float(v.real), float(v.imag)] for k, v in tc.target_state_wire.items()}
                        if tc.target_state_wire is not None
                        else None
                    ),
                    "target_probs_wire": dict(tc.target_probs_wire) if tc.target_probs_wire is not None else None,
                    "min_fidelity": tc.min_fidelity,
                    "max_tvd": tc.max_tvd,
                    "require_entangled": tc.require_entangled,
                    "weight": tc.weight,
                }
                for tc in ver.test_cases
            ],
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO challenges (
                    challenge_id, title, concept_id, difficulty, category, task_type, prompt,
                    summary_json, reference_circuit_json, correct_option_index,
                    verification_json, validation_report_json, created_for_learner_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.challenge.task_id,
                    record.challenge.title,
                    record.challenge.concept_id,
                    record.challenge.difficulty,
                    record.challenge.category,
                    record.challenge.task_type,
                    record.challenge.prompt,
                    record.challenge.model_dump_json(),
                    record.reference_circuit.model_dump_json() if record.reference_circuit else None,
                    record.correct_option_index,
                    json.dumps(ver_payload),
                    record.validation.model_dump_json(),
                    record.created_for_learner_id,
                    record.created_at,
                ),
            )

    def get_generated_task(self, task_id: str) -> InternalTaskSpec | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT summary_json, reference_circuit_json, verification_json FROM challenges WHERE challenge_id = ?",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        return self._deserialize_internal_task(
            str(row["summary_json"]),
            str(row["verification_json"]),
            cast(str | None, row["reference_circuit_json"]),
        )

    def list_generated_tasks(self, learner_id: str | None = None) -> list[InternalTaskSpec]:
        with self._connect() as conn:
            if learner_id is not None:
                rows = conn.execute(
                    """
                    SELECT summary_json, reference_circuit_json, verification_json FROM challenges
                    WHERE created_for_learner_id IS NULL OR created_for_learner_id = ?
                    ORDER BY created_at DESC
                    """,
                    (learner_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT summary_json, reference_circuit_json, verification_json FROM challenges ORDER BY created_at DESC"
                ).fetchall()
        return [
            self._deserialize_internal_task(
                str(r["summary_json"]),
                str(r["verification_json"]),
                cast(str | None, r["reference_circuit_json"]),
            )
            for r in rows
        ]

    def _deserialize_internal_task(
        self,
        summary_json: str,
        verification_json: str,
        reference_circuit_json: str | None = None,
    ) -> InternalTaskSpec:
        summary = TaskSpecSummary.model_validate_json(summary_json)
        ver_raw = json.loads(verification_json)
        sv_raw = ver_raw.get("target_state_wire")
        target_state = (
            {str(k): complex(float(v[0]), float(v[1])) for k, v in sv_raw.items()}
            if isinstance(sv_raw, dict)
            else None
        )
        ref_circuit: Circuit | None = None
        if reference_circuit_json:
            ref_circuit = Circuit.model_validate_json(reference_circuit_json)
        elif ver_raw.get("reference_circuit"):
            ref_circuit = Circuit.model_validate(ver_raw["reference_circuit"])

        test_cases: list[TestCaseSpec] = []
        for tc_raw in ver_raw.get("test_cases", []):
            tc_sv = tc_raw.get("target_state_wire")
            test_cases.append(
                TestCaseSpec(
                    case_id=str(tc_raw["case_id"]),
                    name=str(tc_raw["name"]),
                    visibility="visible" if tc_raw.get("visibility") == "visible" else "hidden",
                    description=str(tc_raw.get("description", "")),
                    initial_gates=tuple(Gate.model_validate(g) for g in tc_raw.get("initial_gates", [])),
                    target_state_wire=(
                        {str(k): complex(float(v[0]), float(v[1])) for k, v in tc_sv.items()}
                        if isinstance(tc_sv, dict)
                        else None
                    ),
                    target_probs_wire=tc_raw.get("target_probs_wire"),
                    min_fidelity=float(tc_raw.get("min_fidelity", 0.99)),
                    max_tvd=float(tc_raw.get("max_tvd", 0.02)),
                    require_entangled=bool(tc_raw.get("require_entangled", False)),
                    weight=float(tc_raw.get("weight", 1.0)),
                )
            )

        ver = TaskVerificationSpec(
            target_state_wire=target_state,
            target_probs_wire=ver_raw.get("target_probs_wire"),
            num_qubits=ver_raw.get("num_qubits"),
            require_measurement=bool(ver_raw.get("require_measurement", False)),
            required_gates=tuple(ver_raw.get("required_gates", [])),
            forbidden_gates=tuple(ver_raw.get("forbidden_gates", [])),
            min_gates=ver_raw.get("min_gates"),
            max_gates=ver_raw.get("max_gates"),
            max_cnots=ver_raw.get("max_cnots"),
            max_depth=ver_raw.get("max_depth"),
            correct_option_index=ver_raw.get("correct_option_index"),
            distractor_misconceptions=tuple(
                (int(p[0]), str(p[1])) for p in ver_raw.get("distractor_misconceptions", [])
            ),
            solution_explanation=str(ver_raw.get("solution_explanation", "")),
            reference_circuit=ref_circuit,
            test_cases=tuple(test_cases),
        )
        return InternalTaskSpec(summary=summary, verification=ver)

    def log_ai_interaction(
        self,
        *,
        learner_id: str | None,
        interaction_type: str,
        provider: str,
        prompt_summary: str,
        response_payload: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_interactions (
                    interaction_id, learner_id, interaction_type, provider, prompt_summary, response_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"ai_{uuid.uuid4().hex[:12]}",
                    learner_id,
                    interaction_type,
                    provider,
                    prompt_summary,
                    json.dumps(response_payload),
                    utc_now_iso(),
                ),
            )

    def save_recommendation_log(
        self,
        recommendation: RecommendationResponse,
        mastery_states: list[ConceptMasteryState],
    ) -> None:
        snapshot = {s.concept_id: s.mastery_score for s in mastery_states}
        items_json = json.dumps([item.model_dump(mode="json") for item in recommendation.items])
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO recommendation_logs (
                    recommendation_id, learner_id, generated_at, strategy, items_json, learner_state_snapshot_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    recommendation.recommendation_id,
                    recommendation.learner_id,
                    recommendation.generated_at,
                    recommendation.strategy,
                    items_json,
                    json.dumps(snapshot),
                ),
            )

    def get_recommendation_logs(self, learner_id: str, limit: int = 20) -> list[RecommendationResponse]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT recommendation_id, learner_id, generated_at, strategy, items_json
                FROM recommendation_logs
                WHERE learner_id = ?
                ORDER BY generated_at DESC, rowid DESC
                LIMIT ?
                """,
                (learner_id, limit),
            ).fetchall()
        results: list[RecommendationResponse] = []
        for row in rows:
            raw_items = json.loads(str(row["items_json"]))
            results.append(
                RecommendationResponse(
                    recommendation_id=str(row["recommendation_id"]),
                    learner_id=str(row["learner_id"]),
                    generated_at=str(row["generated_at"]),
                    strategy=str(row["strategy"]),
                    items=[RecommendationItem.model_validate(item) for item in raw_items],
                )
            )
        return results

    def get_instructor_analytics(self) -> InstructorAnalyticsResponse:
        """Privacy-preserving cohort aggregation across learners (no emails, passwords, or PII)."""
        with self._connect() as conn:
            total_learners_row = conn.execute("SELECT COUNT(*) AS cnt FROM learners").fetchone()
            total_learners = int(total_learners_row["cnt"]) if total_learners_row else 0

            att_summary = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(AVG(passed), 0.0) AS pass_rate FROM attempt_logs"
            ).fetchone()
            total_attempts = int(att_summary["cnt"]) if att_summary else 0
            overall_pass_rate = round(float(att_summary["pass_rate"]), 4) if att_summary else 0.0

            cm_rows = conn.execute(
                """
                SELECT concept_id, AVG(mastery_score) AS avg_m,
                       SUM(CASE WHEN status = 'mastered' THEN 1 ELSE 0 END) AS mast_cnt,
                       COUNT(*) AS learner_cnt
                FROM concept_mastery
                GROUP BY concept_id
                """
            ).fetchall()
            cm_by_cid = {str(r["concept_id"]): r for r in cm_rows}

            mis_rows = conn.execute(
                """
                SELECT misconception_code, title, COUNT(*) AS total_cnt,
                       SUM(CASE WHEN resolved = 0 THEN 1 ELSE 0 END) AS unresolved_cnt
                FROM misconceptions
                GROUP BY misconception_code, title
                ORDER BY total_cnt DESC
                LIMIT 10
                """
            ).fetchall()

            chal_rows = conn.execute(
                """
                SELECT task_id, COUNT(*) AS attempts, SUM(passed) AS passed_cnt,
                       COALESCE(AVG(passed), 0.0) AS pass_rate
                FROM attempt_logs
                GROUP BY task_id
                ORDER BY attempts DESC
                LIMIT 15
                """
            ).fetchall()

        concept_stats: list[CohortConceptStat] = []
        for concept in CONCEPTS:
            r = cm_by_cid.get(concept.concept_id)
            avg_pct = round(float(r["avg_m"]) * 100.0, 2) if r else 0.0
            concept_stats.append(
                CohortConceptStat(
                    concept_id=concept.concept_id,
                    concept_name=concept.name,
                    avg_mastery_percent=avg_pct,
                    mastered_count=int(r["mast_cnt"]) if r else 0,
                    learner_count=int(r["learner_cnt"]) if r else 0,
                )
            )

        avg_mastery_pct = (
            round(sum(cs.avg_mastery_percent for cs in concept_stats) / max(1, len(concept_stats)), 2)
            if total_learners > 0
            else 0.0
        )

        common_misconceptions = [
            CohortMisconceptionStat(
                misconception_code=str(r["misconception_code"]),
                title=str(r["title"]),
                occurrences=int(r["total_cnt"]),
                unresolved_count=int(r["unresolved_cnt"]),
            )
            for r in mis_rows
        ]
        challenge_pass_rates = [
            {
                "task_id": str(r["task_id"]),
                "attempts": int(r["attempts"]),
                "passed": int(r["passed_cnt"]),
                "pass_rate": round(float(r["pass_rate"]), 4),
            }
            for r in chal_rows
        ]

        return InstructorAnalyticsResponse(
            total_learners=total_learners,
            total_attempts=total_attempts,
            overall_pass_rate=overall_pass_rate,
            avg_mastery_percent=avg_mastery_pct,
            concept_stats=concept_stats,
            common_misconceptions=common_misconceptions,
            challenge_pass_rates=challenge_pass_rates,
        )

    def create_workspace(self, request: WorkspaceCreateRequest) -> WorkspaceRecord:
        workspace_id = f"ws_{uuid.uuid4().hex[:12]}"
        created_at = utc_now_iso()
        if request.learner_id is not None:
            with self._connect() as conn:
                exists = conn.execute(
                    "SELECT learner_id FROM learners WHERE learner_id = ?",
                    (request.learner_id,),
                ).fetchone()
                if exists is None:
                    raise PlatformError("not_found", f"Learner '{request.learner_id}' not found.", status_code=404)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workspaces (
                    workspace_id, name, learner_id, circuit_schema_json, code, selected_backend, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workspace_id,
                    request.name,
                    request.learner_id,
                    json.dumps(request.circuit_schema),
                    request.code,
                    request.selected_backend,
                    created_at,
                ),
            )
        return WorkspaceRecord(
            id=workspace_id,
            name=request.name,
            learner_id=request.learner_id,
            circuit_schema=request.circuit_schema,
            code=request.code,
            selected_backend=request.selected_backend,
            created_at=created_at,
        )

    def list_workspaces(self, learner_id: str | None = None) -> list[WorkspaceRecord]:
        with self._connect() as conn:
            if learner_id is not None:
                rows = conn.execute(
                    "SELECT * FROM workspaces WHERE learner_id = ? ORDER BY created_at DESC, rowid DESC",
                    (learner_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workspaces ORDER BY created_at DESC, rowid DESC"
                ).fetchall()
        return [
            WorkspaceRecord(
                id=str(row["workspace_id"]),
                name=str(row["name"]),
                learner_id=cast(str | None, row["learner_id"]),
                circuit_schema=cast(dict[str, Any], json.loads(str(row["circuit_schema_json"]))),
                code=str(row["code"]),
                selected_backend=str(row["selected_backend"]),
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    # --- Privileged Role Invites & CLI Bootstrap (Stage 1 Auth Hardening) ---

    def create_role_invite(
        self,
        *,
        role: Literal["instructor", "researcher", "admin"],
        created_by: str | None = None,
        max_uses: int = 1,
        ttl_hours: int = 168,
    ) -> RoleInviteCreatedResponse:
        invite_id = f"inv_{uuid.uuid4().hex[:12]}"
        plaintext_code = f"qora_{role[:4]}_{secrets.token_urlsafe(12)}"
        code_digest = hash_invite_code(plaintext_code)
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        created_at = now_dt.isoformat().replace("+00:00", "Z")
        expires_at = (now_dt + timedelta(hours=ttl_hours)).isoformat().replace("+00:00", "Z")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO role_invites (
                    invite_id, code_hash, role, created_by, max_uses, used_count, expires_at, revoked, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, 0, ?)
                """,
                (invite_id, code_digest, role, created_by, max_uses, expires_at, created_at),
            )
        summary = RoleInviteSummary(
            invite_id=invite_id,
            role=role,
            created_by=created_by,
            max_uses=max_uses,
            used_count=0,
            expires_at=expires_at,
            revoked=False,
            created_at=created_at,
        )
        return RoleInviteCreatedResponse(invite_code=plaintext_code, invite=summary)

    def list_role_invites(self) -> list[RoleInviteSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM role_invites ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [
            RoleInviteSummary(
                invite_id=str(r["invite_id"]),
                role=cast(Literal["instructor", "researcher", "admin"], str(r["role"])),
                created_by=cast(str | None, r["created_by"]),
                max_uses=int(r["max_uses"]),
                used_count=int(r["used_count"]),
                expires_at=str(r["expires_at"]),
                revoked=bool(int(r["revoked"])),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def revoke_role_invite(self, invite_id: str) -> None:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE role_invites SET revoked = 1 WHERE invite_id = ?",
                (invite_id,),
            )
            if cursor.rowcount == 0:
                raise PlatformError("not_found", f"Invite '{invite_id}' not found.", status_code=404)

    def bootstrap_privileged_user(
        self,
        *,
        username: str,
        password: str,
        display_name: str,
        role: Literal["instructor", "researcher", "admin"] = "admin",
        email: str | None = None,
    ) -> AuthUserInfo:
        """Create a privileged instructor/researcher/admin account directly via CLI bootstrap."""
        if len(password) < 6:
            raise PlatformError("syntax", "Password must be at least 6 characters.", status_code=422)
        now = utc_now_iso()
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        learner_id = username.lower()
        if learner_id == get_demo_learner_id().lower():
            raise PlatformError("conflict", f"Username '{learner_id}' is reserved.", status_code=409)
        pw_hash = hash_password(password)

        with self._connect() as conn:
            dup = conn.execute(
                "SELECT user_id FROM users WHERE username = ? OR (email IS NOT NULL AND email = ?)",
                (username, email),
            ).fetchone()
            if dup is not None:
                raise PlatformError("conflict", "Username or email is already registered.", status_code=409)
            existing_learner = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if existing_learner is None:
                self._insert_learner_rows(
                    conn,
                    learner_id=learner_id,
                    display_name=display_name,
                    email=email,
                    experience_level="advanced",
                    learning_goal=f"{role.title()} cohort oversight",
                    now=now,
                )
            conn.execute(
                """
                INSERT INTO users (user_id, username, email, password_hash, role, learner_id, created_at, last_login_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (user_id, username, email, pw_hash, role, learner_id, now),
            )
        return AuthUserInfo(
            user_id=user_id,
            username=username,
            email=email,
            role=role,
            learner_id=learner_id,
            created_at=now,
            last_login_at=None,
        )

    # --- Stage 6: Consent, Governance, Telemetry & Imported Research Datasets ---

    def _row_to_governance(self, row: sqlite3.Row) -> ParticipantGovernanceStatus:
        return ParticipantGovernanceStatus(
            learner_id=str(row["learner_id"]),
            pseudonym_id=str(row["pseudonym_id"]),
            cohort_type=cast(CohortType, str(row["cohort_type"])),
            study_condition=cast(StudyCondition | None, row["study_condition"]),
            consent_status=cast(ConsentStatus, str(row["consent_status"])),
            consent_version=cast(str | None, row["consent_version"]),
            consent_timestamp=cast(str | None, row["consent_timestamp"]),
            evaluation_participation=bool(int(row["evaluation_participation"])),
            withdrawn_at=cast(str | None, row["withdrawn_at"]),
            retention_policy=str(row["retention_policy"]),
            research_expired_at=(
                cast(str | None, row["research_expired_at"])
                if "research_expired_at" in row.keys()
                else None
            ),
            updated_at=str(row["updated_at"]),
            ethics_notice=_ETHICS_NOTICE,
        )

    def get_participant_governance(self, learner_id: str) -> ParticipantGovernanceStatus:
        with self._connect() as conn:
            learner = conn.execute(
                "SELECT learner_id FROM learners WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if learner is None:
                raise PlatformError("not_found", f"Learner '{learner_id}' not found.", status_code=404)
            row = conn.execute(
                "SELECT * FROM participant_governance WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
            if row is None:
                now = utc_now_iso()
                conn.execute(
                    """
                    INSERT INTO participant_governance (
                        learner_id, cohort_type, study_condition, consent_status, consent_version,
                        consent_timestamp, evaluation_participation, withdrawn_at, retention_policy,
                        pseudonym_id, updated_at
                    ) VALUES (?, 'developer_test', NULL, 'not_requested', NULL, NULL, 0, NULL, 'standard_90d', ?, ?)
                    """,
                    (learner_id, compute_pseudonym_id(learner_id), now),
                )
                row = conn.execute(
                    "SELECT * FROM participant_governance WHERE learner_id = ?",
                    (learner_id,),
                ).fetchone()
        assert row is not None
        return self._row_to_governance(row)

    def update_participant_consent(
        self,
        learner_id: str,
        request: ConsentUpdateRequest,
    ) -> ParticipantGovernanceStatus:
        self.get_participant_governance(learner_id)
        now = utc_now_iso()
        eval_part = 1 if request.consent_status == "granted" else 0
        withdrawn_at = now if request.consent_status == "withdrawn" else None
        consent_ts = now if request.consent_status in {"granted", "declined"} else None
        retention = "withdrawn_purge" if request.consent_status == "withdrawn" and request.purge_telemetry else "standard_90d"

        with self._connect() as conn:
            if request.consent_status == "withdrawn":
                conn.execute(
                    """
                    UPDATE participant_governance
                    SET consent_status = 'withdrawn',
                        consent_version = ?,
                        evaluation_participation = 0,
                        withdrawn_at = ?,
                        retention_policy = ?,
                        updated_at = ?
                    WHERE learner_id = ?
                    """,
                    (request.consent_version, withdrawn_at, retention, now, learner_id),
                )
                if request.purge_telemetry:
                    conn.execute("DELETE FROM development_ai_events WHERE learner_id = ?", (learner_id,))
                    conn.execute("DELETE FROM ai_interactions WHERE learner_id = ?", (learner_id,))
                    conn.execute("DELETE FROM recommendation_logs WHERE learner_id = ?", (learner_id,))
                    conn.execute("DELETE FROM hint_usage_logs WHERE learner_id = ?", (learner_id,))
                    conn.execute("DELETE FROM misconceptions WHERE learner_id = ?", (learner_id,))
                    conn.execute("DELETE FROM attempt_logs WHERE learner_id = ?", (learner_id,))
                    conn.execute("DELETE FROM lesson_progress WHERE learner_id = ?", (learner_id,))
            else:
                conn.execute(
                    """
                    UPDATE participant_governance
                    SET consent_status = ?,
                        consent_version = ?,
                        consent_timestamp = ?,
                        evaluation_participation = ?,
                        withdrawn_at = NULL,
                        retention_policy = 'standard_90d',
                        research_expired_at = NULL,
                        updated_at = ?
                    WHERE learner_id = ?
                    """,
                    (request.consent_status, request.consent_version, consent_ts, eval_part, now, learner_id),
                )
            row = conn.execute(
                "SELECT * FROM participant_governance WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
        assert row is not None
        return self._row_to_governance(row)

    def assign_participant_cohort(
        self,
        learner_id: str,
        request: CohortAssignmentRequest,
    ) -> ParticipantGovernanceStatus:
        """Assign research cohort/condition metadata without altering participant consent_status."""
        self.get_participant_governance(learner_id)
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE participant_governance
                SET cohort_type = ?,
                    study_condition = ?,
                    retention_policy = ?,
                    updated_at = ?
                WHERE learner_id = ?
                """,
                (request.cohort_type, request.study_condition, request.retention_policy, now, learner_id),
            )
            row = conn.execute(
                "SELECT * FROM participant_governance WHERE learner_id = ?",
                (learner_id,),
            ).fetchone()
        assert row is not None
        return self._row_to_governance(row)

    def list_participant_governance(self) -> list[ParticipantGovernanceStatus]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM participant_governance ORDER BY updated_at DESC, learner_id ASC"
            ).fetchall()
        return [self._row_to_governance(r) for r in rows]

    def log_development_ai_event(
        self,
        *,
        learner_id: str | None,
        event_type: str,
        task_id: str | None = None,
        circuit_id: str | None = None,
        ai_diagnosis_category: str | None = None,
        diagnosis_ground_truth: str | None = None,
        diagnosis_correct: bool | None = None,
        repair_strategy: str | None = None,
        repair_status: str | None = None,
        circuit_equivalent: bool | None = None,
        task_correct: bool | None = None,
        verified: bool | None = None,
        repair_iterations: int | None = None,
        gate_count_before: int | None = None,
        gate_count_after: int | None = None,
        depth_before: int | None = None,
        depth_after: int | None = None,
        cnot_count_before: int | None = None,
        cnot_count_after: int | None = None,
        state_fidelity: float | None = None,
        measurement_tvd: float | None = None,
        execution_outcome: str = "success",
        backend: str | None = None,
        runtime_ms: float | None = None,
        provider: str | None = None,
        created_at: str | None = None,
    ) -> str:
        event_id = f"dev_{uuid.uuid4().hex[:12]}"
        ts = created_at or utc_now_iso()
        with self._connect() as conn:
            effective_lid = learner_id
            if effective_lid is not None:
                exists = conn.execute(
                    "SELECT learner_id FROM learners WHERE learner_id = ?",
                    (effective_lid,),
                ).fetchone()
                if exists is None:
                    effective_lid = None
            conn.execute(
                """
                INSERT INTO development_ai_events (
                    event_id, learner_id, event_type, task_id, circuit_id,
                    ai_diagnosis_category, diagnosis_ground_truth, diagnosis_correct,
                    repair_strategy, repair_status, circuit_equivalent, task_correct,
                    verified, repair_iterations, gate_count_before, gate_count_after,
                    depth_before, depth_after, cnot_count_before, cnot_count_after,
                    state_fidelity, measurement_tvd, execution_outcome, backend,
                    runtime_ms, provider, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    effective_lid,
                    event_type,
                    task_id,
                    circuit_id,
                    ai_diagnosis_category,
                    diagnosis_ground_truth,
                    (1 if diagnosis_correct else 0) if diagnosis_correct is not None else None,
                    repair_strategy,
                    repair_status,
                    (1 if circuit_equivalent else 0) if circuit_equivalent is not None else None,
                    (1 if task_correct else 0) if task_correct is not None else None,
                    (1 if verified else 0) if verified is not None else None,
                    repair_iterations,
                    gate_count_before,
                    gate_count_after,
                    depth_before,
                    depth_after,
                    cnot_count_before,
                    cnot_count_after,
                    state_fidelity,
                    measurement_tvd,
                    execution_outcome,
                    backend,
                    runtime_ms,
                    provider,
                    ts,
                ),
            )
        return event_id

    def list_development_ai_events(self, learner_id: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if learner_id is not None:
                rows = conn.execute(
                    "SELECT * FROM development_ai_events WHERE learner_id = ? ORDER BY created_at ASC, rowid ASC",
                    (learner_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM development_ai_events ORDER BY created_at ASC, rowid ASC"
                ).fetchall()
        return [dict(r) for r in rows]

    def save_imported_research_dataset(self, bundle: ResearchDatasetBundle) -> ResearchDatasetSummary:
        imported_at = utc_now_iso()
        meta = bundle.metadata
        with self._connect() as conn:
            dup = conn.execute(
                "SELECT dataset_id FROM imported_research_datasets WHERE dataset_id = ?",
                (meta.dataset_id,),
            ).fetchone()
            if dup is not None:
                raise PlatformError(
                    "conflict",
                    f"Research dataset '{meta.dataset_id}' has already been imported.",
                    status_code=409,
                )
            conn.execute(
                """
                INSERT INTO imported_research_datasets (
                    dataset_id, dataset_version, schema_version, cohort_type, exported_at,
                    imported_at, checksum_sha256, learning_event_count, development_event_count,
                    metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meta.dataset_id,
                    meta.dataset_version,
                    meta.schema_version,
                    meta.cohort_type,
                    meta.exported_at,
                    imported_at,
                    meta.checksum_sha256,
                    len(bundle.learning_events),
                    len(bundle.development_events),
                    meta.model_dump_json(),
                ),
            )
            for le in bundle.learning_events:
                conn.execute(
                    """
                    INSERT INTO imported_learning_events (
                        dataset_id, event_id, participant_id, cohort_type, study_condition, event_phase, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        meta.dataset_id,
                        le.event_id,
                        le.participant_id,
                        le.cohort_type,
                        le.study_condition,
                        le.event_phase,
                        le.model_dump_json(),
                    ),
                )
            for de in bundle.development_events:
                conn.execute(
                    """
                    INSERT INTO imported_development_events (
                        dataset_id, event_id, participant_id, cohort_type, event_type, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        meta.dataset_id,
                        de.event_id,
                        de.participant_id,
                        de.cohort_type,
                        de.event_type,
                        de.model_dump_json(),
                    ),
                )
        return ResearchDatasetSummary(
            dataset_id=meta.dataset_id,
            dataset_version=meta.dataset_version,
            schema_version=meta.schema_version,
            cohort_type=meta.cohort_type,
            imported_at=imported_at,
            exported_at=meta.exported_at,
            checksum_sha256=meta.checksum_sha256,
            learning_event_count=len(bundle.learning_events),
            development_event_count=len(bundle.development_events),
        )

    def list_imported_research_datasets(self) -> list[ResearchDatasetSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM imported_research_datasets ORDER BY imported_at DESC, dataset_id ASC"
            ).fetchall()
        return [
            ResearchDatasetSummary(
                dataset_id=str(r["dataset_id"]),
                dataset_version=str(r["dataset_version"]),
                schema_version=str(r["schema_version"]),
                cohort_type=cast(DatasetCohortScope, str(r["cohort_type"])),
                imported_at=str(r["imported_at"]),
                exported_at=str(r["exported_at"]),
                checksum_sha256=str(r["checksum_sha256"]),
                learning_event_count=int(r["learning_event_count"]),
                development_event_count=int(r["development_event_count"]),
            )
            for r in rows
        ]

    def get_imported_research_dataset(self, dataset_id: str) -> ResearchDatasetBundle:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT metadata_json FROM imported_research_datasets WHERE dataset_id = ?",
                (dataset_id,),
            ).fetchone()
            if row is None:
                raise PlatformError("not_found", f"Imported research dataset '{dataset_id}' not found.", status_code=404)
            le_rows = conn.execute(
                "SELECT payload_json FROM imported_learning_events WHERE dataset_id = ? ORDER BY rowid ASC",
                (dataset_id,),
            ).fetchall()
            de_rows = conn.execute(
                "SELECT payload_json FROM imported_development_events WHERE dataset_id = ? ORDER BY rowid ASC",
                (dataset_id,),
            ).fetchall()
        return ResearchDatasetBundle(
            metadata=ResearchDatasetMetadata.model_validate_json(str(row["metadata_json"])),
            learning_events=[ResearchLearningEvent.model_validate_json(str(r["payload_json"])) for r in le_rows],
            development_events=[ResearchDevelopmentEvent.model_validate_json(str(r["payload_json"])) for r in de_rows],
        )

    @staticmethod
    def _is_on_or_before_utc(ts_raw: str | None, cutoff_dt: datetime) -> bool:
        if not ts_raw or not ts_raw.strip():
            return False
        try:
            return parse_iso_timestamp(ts_raw) <= cutoff_dt
        except ValueError:
            return False

    def count_expired_participant_research_records(
        self,
        learner_id: str,
        *,
        as_of_iso: str,
    ) -> dict[str, int]:
        """Count research telemetry rows for a participant eligible for expiration cleanup without mutating DB."""
        as_of_dt = parse_iso_timestamp(as_of_iso)
        with self._connect() as conn:
            dev_rows = conn.execute(
                "SELECT event_id, created_at FROM development_ai_events WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()
            ai_rows = conn.execute(
                "SELECT interaction_id, created_at FROM ai_interactions WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()
        dev_count = sum(1 for r in dev_rows if self._is_on_or_before_utc(str(r["created_at"]), as_of_dt))
        ai_count = sum(1 for r in ai_rows if self._is_on_or_before_utc(str(r["created_at"]), as_of_dt))
        return {
            "development_ai_events": dev_count,
            "ai_interactions": ai_count,
        }

    def purge_expired_participant_research_data(
        self,
        learner_id: str,
        *,
        as_of_iso: str,
    ) -> dict[str, int]:
        """Atomically purge expired research telemetry for one participant while preserving identity, consent history, and operational learning records."""
        as_of_dt = parse_iso_timestamp(as_of_iso)
        now = utc_now_iso()
        with self._connect() as conn:
            dev_rows = conn.execute(
                "SELECT event_id, created_at FROM development_ai_events WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()
            ai_rows = conn.execute(
                "SELECT interaction_id, created_at FROM ai_interactions WHERE learner_id = ?",
                (learner_id,),
            ).fetchall()
            dev_ids = [
                str(r["event_id"]) for r in dev_rows if self._is_on_or_before_utc(str(r["created_at"]), as_of_dt)
            ]
            ai_ids = [
                str(r["interaction_id"]) for r in ai_rows if self._is_on_or_before_utc(str(r["created_at"]), as_of_dt)
            ]
            for eid in dev_ids:
                conn.execute("DELETE FROM development_ai_events WHERE event_id = ?", (eid,))
            for iid in ai_ids:
                conn.execute("DELETE FROM ai_interactions WHERE interaction_id = ?", (iid,))
            conn.execute(
                """
                UPDATE participant_governance
                SET research_expired_at = COALESCE(research_expired_at, ?),
                    evaluation_participation = 0,
                    updated_at = ?
                WHERE learner_id = ?
                """,
                (as_of_iso, now, learner_id),
            )
        return {
            "development_ai_events": len(dev_ids),
            "ai_interactions": len(ai_ids),
        }

    def list_expired_imported_datasets(self, *, cutoff_iso: str) -> list[dict[str, Any]]:
        """List imported research datasets whose imported_at timestamp is on or before cutoff_iso."""
        cutoff_dt = parse_iso_timestamp(cutoff_iso)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT dataset_id, learning_event_count, development_event_count, imported_at
                FROM imported_research_datasets
                ORDER BY imported_at ASC, dataset_id ASC
                """,
            ).fetchall()
        return [
            {
                "dataset_id": str(r["dataset_id"]),
                "record_count": 1 + int(r["learning_event_count"]) + int(r["development_event_count"]),
                "imported_at": str(r["imported_at"]),
            }
            for r in rows
            if self._is_on_or_before_utc(str(r["imported_at"]), cutoff_dt)
        ]

    def purge_imported_research_dataset(self, dataset_id: str) -> int:
        """Delete one expired imported research dataset bundle and its cascaded imported events."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT learning_event_count, development_event_count FROM imported_research_datasets WHERE dataset_id = ?",
                (dataset_id,),
            ).fetchone()
            if row is None:
                return 0
            count = 1 + int(row["learning_event_count"]) + int(row["development_event_count"])
            conn.execute("DELETE FROM imported_research_datasets WHERE dataset_id = ?", (dataset_id,))
        return count

    def save_retention_cleanup_log(self, record: RetentionCleanupRecord) -> None:
        """Persist an auditable retention cleanup run record without sensitive direct identifiers."""
        details_payload = {
            "deleted_counts_by_table": record.deleted_counts_by_table,
            "affected_pseudonyms": record.affected_pseudonyms,
            "participant_actions": [a.model_dump(mode="json") for a in record.participant_actions],
            "warnings": record.warnings,
            "errors": record.errors,
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO retention_cleanup_logs (
                    cleanup_id, executed_at, as_of_timestamp, policy_applied,
                    affected_participants, affected_records, skipped_unknown_policy,
                    dry_run, status, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.cleanup_id,
                    record.executed_at,
                    record.as_of_timestamp,
                    record.policy_applied,
                    record.affected_participants,
                    record.affected_records,
                    record.skipped_unknown_policy,
                    1 if record.dry_run else 0,
                    record.status,
                    json.dumps(details_payload, sort_keys=True),
                ),
            )

    def list_retention_cleanup_logs(self, *, limit: int = 50) -> list[RetentionCleanupRecord]:
        """Return recent auditable retention cleanup records ordered most-recent first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM retention_cleanup_logs ORDER BY executed_at DESC, rowid DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        out: list[RetentionCleanupRecord] = []
        for r in rows:
            details = json.loads(str(r["details_json"]))
            actions = [
                RetentionParticipantAction.model_validate(a)
                for a in details.get("participant_actions", [])
            ]
            out.append(
                RetentionCleanupRecord(
                    cleanup_id=str(r["cleanup_id"]),
                    executed_at=str(r["executed_at"]),
                    as_of_timestamp=str(r["as_of_timestamp"]),
                    policy_applied=str(r["policy_applied"]),
                    dry_run=bool(int(r["dry_run"])),
                    status=cast(RetentionRunStatus, str(r["status"])),
                    affected_participants=int(r["affected_participants"]),
                    affected_records=int(r["affected_records"]),
                    skipped_unknown_policy=int(r["skipped_unknown_policy"]),
                    deleted_counts_by_table={
                        str(k): int(v) for k, v in details.get("deleted_counts_by_table", {}).items()
                    },
                    affected_pseudonyms=[str(p) for p in details.get("affected_pseudonyms", [])],
                    participant_actions=actions,
                    warnings=[str(w) for w in details.get("warnings", [])],
                    errors=[str(e) for e in details.get("errors", [])],
                )
            )
        return out
