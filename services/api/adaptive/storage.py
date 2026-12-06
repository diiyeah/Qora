"""SQLite persistence layer with versioned migrations (v1-v3) for QORA Phase 3."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Iterator, Literal, cast
import uuid

from packages.schema.adaptive import (
    AttemptRecord,
    AuthResponse,
    AuthUserInfo,
    CohortConceptStat,
    CohortMisconceptionStat,
    ConceptMasteryState,
    CreateLearnerRequest,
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
    RecommendationItem,
    RecommendationResponse,
    RegisterRequest,
    TaskSpecSummary,
    WorkspaceCreateRequest,
    WorkspaceRecord,
)
from packages.schema.models import Circuit, Gate
from services.api.adaptive.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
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
    recommend_difficulty_tier,
    status_display_label,
    utc_now_iso,
)
from services.api.errors import PlatformError

DEFAULT_DB_PATH = Path("data/qora.db")


def get_db_path() -> str:
    return os.environ.get("QORA_DB_PATH", str(DEFAULT_DB_PATH))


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


class LearnerStorage:
    """Persistent SQLite storage with explicit schema migrations (v1-v3)."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = str(db_path) if db_path is not None else get_db_path()
        self._memory_conn: sqlite3.Connection | None = None
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._run_migrations()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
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
        with self._connect() as conn:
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

    def register_user(self, request: RegisterRequest) -> AuthResponse:
        now = utc_now_iso()
        user_id = f"usr_{uuid.uuid4().hex[:12]}"
        session_id = f"ses_{uuid.uuid4().hex[:12]}"
        learner_id = request.username.lower()
        pw_hash = hash_password(request.password)

        with self._connect() as conn:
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
                    mastery_traces_json, diagnosis_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
