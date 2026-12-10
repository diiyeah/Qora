from __future__ import annotations

import os
import sys
from types import ModuleType, SimpleNamespace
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


@pytest.mark.parametrize("pooled", [False, True])
def test_postgres_connection_translates_sqlite_compatibility_syntax(
    monkeypatch: pytest.MonkeyPatch, pooled: bool,
) -> None:
    row_factory = object()
    rows_module = ModuleType("psycopg.rows")
    setattr(rows_module, "dict_row", row_factory)
    driver_module = ModuleType("psycopg")
    setattr(driver_module, "rows", rows_module)
    monkeypatch.setitem(sys.modules, "psycopg", driver_module)
    monkeypatch.setitem(sys.modules, "psycopg.rows", rows_module)
    statements: list[tuple[str, tuple[object, ...]]] = []

    class FakeDbApiConnection:
        row_factory: object = None

        def execute(self, sql: str, params: tuple[object, ...] = ()) -> "FakeDbApiConnection":
            statements.append((sql, params))
            return self

    raw = FakeDbApiConnection()
    pooled_connection = SimpleNamespace(driver_connection=raw, execute=raw.execute) if pooled else raw
    connection = PostgresConnection(SimpleNamespace(raw_connection=lambda: pooled_connection))
    assert raw.row_factory is row_factory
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
