"""Small DB-API compatibility layer for the existing SQLite-shaped SQL.

PostgreSQL support is opt-in. Keeping translation in this module lets the
storage implementation retain SQLite for local development and unit tests.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any


class PostgresConnection:
    """Expose the subset of sqlite connection APIs used by LearnerStorage."""

    def __init__(self, engine: Any) -> None:
        self._connection = engine.raw_connection()
        dict_row: Any = None
        try:
            from psycopg.rows import dict_row as _dict_row

            dict_row = _dict_row
        except ImportError:
            dict_row = None
        if dict_row is not None:
            if hasattr(self._connection, "driver_connection") and self._connection.driver_connection is not None:
                self._connection.driver_connection.row_factory = dict_row
            else:
                self._connection.row_factory = dict_row

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        pragma = re.fullmatch(r"\s*PRAGMA\s+table_info\((\w+)\)\s*;?\s*", sql, re.IGNORECASE)
        if pragma:
            return self._connection.execute(
                "SELECT column_name AS name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s ORDER BY ordinal_position",
                (pragma.group(1),),
            )
        if re.match(r"\s*PRAGMA\s+(foreign_keys|journal_mode)\b", sql, re.IGNORECASE):
            return self._connection.execute("SELECT 1 WHERE FALSE")

        ignore_conflicts = bool(re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\b", sql, re.IGNORECASE))
        if ignore_conflicts:
            sql = re.sub(
                r"(\s*INSERT)\s+OR\s+IGNORE(\s+INTO\b)",
                r"\1\2",
                sql,
                count=1,
                flags=re.IGNORECASE,
            )
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        sql = re.sub(r"\browid\b", "ctid", sql, flags=re.IGNORECASE)
        query = _qmark_to_format(sql)
        normalized_params = tuple(_normalize_param(param) for param in params)
        return self._connection.execute(query, normalized_params)

    def executescript(self, script: str) -> None:
        # Migration scripts contain only DDL statements; no semicolons occur in
        # their string literals, so splitting preserves each statement.
        for statement in script.split(";"):
            if statement.strip():
                self.execute(statement)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


@lru_cache(maxsize=8)
def create_postgres_engine(url: str) -> Any:
    """Create a pooled SQLAlchemy engine using psycopg 3 row mappings."""
    try:
        from psycopg.rows import dict_row
        from sqlalchemy import create_engine
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL support requires the optional dependencies; install with `uv sync --extra postgres`."
        ) from exc
    return create_engine(url, pool_pre_ping=True)


def _normalize_param(value: Any) -> Any:
    # psycopg distinguishes bool from integer columns; this codebase stores
    # SQLite booleans as INTEGER values.
    return int(value) if isinstance(value, bool) else value


def _qmark_to_format(sql: str) -> str:
    """Translate positional SQLite placeholders without touching SQL literals."""
    output: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(sql):
        char = sql[i]
        if quote:
            output.append(char)
            if char == quote:
                if i + 1 < len(sql) and sql[i + 1] == quote:
                    output.append(sql[i + 1])
                    i += 1
                else:
                    quote = None
        elif char in {"'", '"'}:
            quote = char
            output.append(char)
        elif char == "?":
            output.append("%s")
        else:
            output.append(char)
        i += 1
    return "".join(output)
