from __future__ import annotations

import os
from types import SimpleNamespace
import uuid

import pytest

from packages.schema.adaptive import CreateLearnerRequest
from services.api.adaptive.postgres_compat import PostgresConnection, _qmark_to_format
from services.api.adaptive.storage import LearnerStorage, get_database_url


def test_qmark_conversion_ignores_quoted_question_marks() -> None:
    assert _qmark_to_format("SELECT '?' AS literal, value FROM t WHERE id = ?") == (
        "SELECT '?' AS literal, value FROM t WHERE id = %s"
    )


def test_postgres_url_uses_sqlalchemy_psycopg_dialect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QORA_DATABASE_URL", "postgresql://qora:secret@localhost/qora")
    assert get_database_url() == "postgresql+psycopg://qora:secret@localhost/qora"


def test_postgres_connection_translates_sqlite_compatibility_syntax() -> None:
    statements: list[tuple[str, tuple[object, ...]]] = []

    class FakeDbApiConnection:
        def execute(self, sql: str, params: tuple[object, ...] = ()) -> "FakeDbApiConnection":
            statements.append((sql, params))
            return self

    connection = PostgresConnection(SimpleNamespace(raw_connection=lambda: FakeDbApiConnection()))
    connection.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", ("u1",))
    connection.execute("SELECT * FROM users ORDER BY rowid DESC", ())

    assert statements == [
        ("INSERT INTO users (user_id) VALUES (%s) ON CONFLICT DO NOTHING", ("u1",)),
        ("SELECT * FROM users ORDER BY ctid DESC", ()),
    ]




@pytest.mark.skipif(not os.getenv("QORA_TEST_POSTGRES_URL"), reason="PostgreSQL integration URL is not configured")
def test_postgres_migrations_and_learner_persistence() -> None:
    url = os.environ["QORA_TEST_POSTGRES_URL"]
    learner_id = f"pg-test-{uuid.uuid4().hex}"
    storage = LearnerStorage(db_path=url)
    try:
        created = storage.create_learner(
            CreateLearnerRequest(learner_id=learner_id, display_name="PostgreSQL integration")
        )
        assert created.learner_id == learner_id

        reopened = LearnerStorage(db_path=url)
        persisted = reopened.get_learner_profile(learner_id)
        assert persisted.learner_id == learner_id
        assert persisted.display_name == "PostgreSQL integration"
    finally:
        with storage._connect() as connection:
            connection.execute("DELETE FROM learners WHERE learner_id = ?", (learner_id,))
