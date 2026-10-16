"""Tests for the db_* workflow activities.

The target database and the workflow-service metadata DB are both SQLite
files, so these run without PostgreSQL.
"""

from __future__ import annotations

import datetime as dt
import decimal
import os
import uuid

from cryptography.fernet import Fernet

os.environ.setdefault("ENCRYPTION_KEY", Fernet.generate_key().decode())

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from docforensic_common.security import encrypt  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.dialects import postgresql, sqlite  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.activities.database_activities import (  # noqa: E402
    DbConnectionActivity,
    DbDeleteRowsActivity,
    DbExecuteActivity,
    DbInsertRowsActivity,
    DbQueryActivity,
    DbUpdateRowsActivity,
)
from app.activities.database_activities import db_connection as db_connection_module  # noqa: E402
from app.activities.database_activities import utils as db_utils  # noqa: E402
from app.activities.database_activities.db_rows import (  # noqa: E402
    build_delete_statement,
    build_insert_statements,
    build_update_statement,
)
from app.activities.database_activities.utils import (  # noqa: E402
    DbActivityError,
    classify_sql,
    parse_columns,
    parse_json_arg,
    quote_column,
    quote_table,
)
from app.clients import db_client  # noqa: E402
from app.models.db_connection import DbConnection  # noqa: E402
from app.services.graph import (  # noqa: E402
    WorkflowValidationError,
    find_db_connection_node,
    validate_db_connection_dependencies,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def target_engine(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'target.db'}")
    async with engine.begin() as conn:
        await conn.execute(text(
            "CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, qty INTEGER)"
        ))
        await conn.execute(text(
            "INSERT INTO orders (id, status, qty) VALUES "
            "(1, 'pending', 2), (2, 'pending', 5), (3, 'done', 1)"
        ))
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def meta_session(tmp_path, monkeypatch):
    """Workflow-service metadata DB holding the db_connections table."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'meta.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(DbConnection.__table__.create)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db_utils, "SessionLocal", session_factory)
    monkeypatch.setattr(db_connection_module, "SessionLocal", session_factory)
    yield session_factory
    await engine.dispose()


@pytest_asyncio.fixture
async def saved_connection(meta_session, target_engine, monkeypatch):
    """A saved connection whose engine resolves to the SQLite target."""
    async with meta_session() as db:
        conn = DbConnection(
            owner_email="default@tdf.com",
            connection_name="test",
            db_type="postgresql",
            host="dbhost",
            port=5432,
            database="shop",
            username="u",
            password_encrypted=encrypt("secret"),
        )
        db.add(conn)
        await db.commit()
        await db.refresh(conn)

    monkeypatch.setattr(db_client, "get_engine", lambda c, database=None: target_engine)
    return conn


async def _count(engine, where: str = "1=1") -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text(f"SELECT COUNT(*) FROM orders WHERE {where}"))).scalar()


# ---------------------------------------------------------------------------
# SQL classification / identifiers / inputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "kind"),
    [
        ("SELECT 1", "read"),
        ("  with x as (select 1) select * from x", "read"),
        ("(SELECT 1)", "read"),
        ("SELECT 1;", "read"),
        ("-- note\nSELECT 1", "read"),
        ("SELECT ';' AS semi", "read"),
        ('SELECT 1 AS ";"', "read"),
        ("SELECT $$a;b$$", "read"),
        ("SELECT $tag$a;b$tag$", "read"),
        ("SELECT 'it''s; fine'", "read"),
        ("/* ; */ SELECT 1", "read"),
        ("INSERT INTO t VALUES (1)", "write"),
        ("update t set a = 1", "write"),
        ("DELETE FROM t", "write"),
        ("DROP TABLE t", "ddl"),
        ("truncate t", "ddl"),
        ("SELECT 1; DROP TABLE t", "multi"),
        ("SELECT 1; -- trailing", "read"),
        ("COPY t TO '/tmp/x'", "other"),
        ("DO $$ BEGIN END $$", "other"),
        ("", "other"),
    ],
)
def test_classify_sql(sql, kind):
    assert classify_sql(sql) == kind


def test_quote_identifiers():
    pg = postgresql.dialect()
    assert quote_table("orders", pg) == "orders"
    assert quote_table("public.orders", pg) == "public.orders"
    assert quote_table("user", pg) == '"user"'  # reserved word
    assert quote_column("Status", pg) == '"Status"'
    for bad in ("orders; drop", 'a"b', "a.b.c", "1abc", "", None, "a b"):
        with pytest.raises(DbActivityError):
            quote_table(bad, pg)
    with pytest.raises(DbActivityError):
        quote_column("a.b", pg)


def test_parse_inputs():
    assert parse_json_arg('{"a": 1}', "params", dict) == {"a": 1}
    assert parse_json_arg({"a": 1}, "params", dict) == {"a": 1}
    assert parse_json_arg("", "params", dict) is None
    with pytest.raises(DbActivityError):
        parse_json_arg("{bad", "params", dict)
    with pytest.raises(DbActivityError):
        parse_json_arg("[1]", "params", dict)
    assert parse_columns("id, name", "c") == ["id", "name"]
    assert parse_columns('["id"]', "c") == ["id"]
    assert parse_columns(["id"], "c") == ["id"]


def test_to_json_safe():
    value = {
        "d": decimal.Decimal("2.50"),
        "i": decimal.Decimal("3"),
        "ts": dt.datetime(2026, 1, 2, 3, 4, 5),
        "u": uuid.UUID("12345678-1234-5678-1234-567812345678"),
        "b": b"\x00\x01",
        "td": dt.timedelta(seconds=90),
        "l": [decimal.Decimal("1.5")],
    }
    assert db_client.to_json_safe(value) == {
        "d": 2.5,
        "i": 3,
        "ts": "2026-01-02T03:04:05",
        "u": "12345678-1234-5678-1234-567812345678",
        "b": "AAE=",
        "td": 90.0,
        "l": [1.5],
    }


def test_safe_error_masks_password():
    exc = RuntimeError("password authentication failed: hunter2")
    assert "hunter2" not in db_client.safe_error(exc, "hunter2")


def test_clamps():
    assert db_client.clamp_timeout(None) == db_client.DEFAULT_TIMEOUT_SECONDS
    assert db_client.clamp_timeout(9999) == db_client.MAX_TIMEOUT_SECONDS
    assert db_client.clamp_max_rows(10**9) == db_client.MAX_ROWS_LIMIT
    with pytest.raises(db_client.DbClientError):
        db_client.clamp_max_rows("abc")


def test_platform_database_guard(monkeypatch):
    monkeypatch.setattr(
        db_client.settings,
        "database_url",
        "postgresql+asyncpg://postgres:postgres@postgresql:5432/workflow_db",
    )
    assert db_client.is_platform_database("postgresql", 5432, "workflow_db")
    assert not db_client.is_platform_database("postgresql", 5432, "shop")
    assert not db_client.is_platform_database("otherhost", 5432, "workflow_db")


def test_unsupported_db_type():
    assert db_client.normalize_db_type("Postgres") == "postgresql"
    with pytest.raises(db_client.DbClientError):
        db_client.normalize_db_type("oracle")


# ---------------------------------------------------------------------------
# Row SQL builders
# ---------------------------------------------------------------------------


def test_build_insert_chunks_and_conflict():
    pg = postgresql.dialect()
    rows = [{"id": i, "status": "x"} for i in range(2500)]
    statements = build_insert_statements("orders", rows, pg, on_conflict="update",
                                         conflict_columns=["id"])
    assert len(statements) == 3
    sql, params = statements[0]
    assert sql.startswith("INSERT INTO orders (id, status) VALUES (:r0_c0, :r0_c1)")
    assert sql.endswith("ON CONFLICT (id) DO UPDATE SET status = EXCLUDED.status")
    assert params["r0_c0"] == 0

    with pytest.raises(DbActivityError):
        build_insert_statements("orders", rows, pg, on_conflict="update")
    with pytest.raises(DbActivityError):
        build_insert_statements("orders", [], pg)
    with pytest.raises(DbActivityError):
        build_insert_statements("orders", [{"bad col": 1}], pg)


def test_build_update_delete_where():
    lite = sqlite.dialect()
    clause, params = build_update_statement(
        "orders", {"status": "done"}, {"id": [1, 2], "qty": None}, lite
    )
    assert str(clause) == (
        "UPDATE orders SET status = :v0 WHERE id IN (__[POSTCOMPILE_w0]) AND qty IS NULL"
    )
    assert params == {"v0": "done", "w0": [1, 2]}

    with pytest.raises(DbActivityError):
        build_delete_statement("orders", {}, lite)
    with pytest.raises(DbActivityError):
        build_update_statement("orders", {}, {"id": 1}, lite)


# ---------------------------------------------------------------------------
# Activities (SQLite target)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_db_query(saved_connection):
    result = await DbQueryActivity().run(
        {"query": "SELECT id, status FROM orders WHERE status = :status ORDER BY id",
         "params": {"status": "pending"}, "max_rows": 1},
        {"connection_id": saved_connection.id},
        {},
    )
    assert result["success"], result["error"]
    data = result["data"]
    assert data["rows"] == [{"id": 1, "status": "pending"}]
    assert data["truncated"] is True
    assert data["columns"] == ["id", "status"]
    assert data["first_row"] == {"id": 1, "status": "pending"}


@pytest.mark.asyncio
async def test_db_query_params_as_json_string(saved_connection):
    result = await DbQueryActivity().run(
        {"query": "SELECT COUNT(*) AS n FROM orders WHERE status = :s", "params": '{"s": "done"}'},
        {"connection_id": saved_connection.id},
        {},
    )
    assert result["success"], result["error"]
    assert result["data"]["first_row"] == {"n": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sql",
    ["DELETE FROM orders", "SELECT 1; DELETE FROM orders", "DROP TABLE orders"],
)
async def test_db_query_rejects_non_select(saved_connection, target_engine, sql):
    result = await DbQueryActivity().run({"query": sql}, {"connection_id": saved_connection.id}, {})
    assert not result["success"]
    assert await _count(target_engine) == 3


@pytest.mark.asyncio
async def test_db_query_without_connection(meta_session):
    result = await DbQueryActivity().run({"query": "SELECT 1"}, {}, {})
    assert not result["success"]
    assert "db_connection" in result["error"]


@pytest.mark.asyncio
async def test_db_query_unknown_connection(meta_session):
    result = await DbQueryActivity().run({"query": "SELECT 1"}, {"connection_id": 999}, {})
    assert not result["success"]
    assert "not found" in result["error"]


@pytest.mark.asyncio
async def test_db_query_sql_error(saved_connection):
    result = await DbQueryActivity().run(
        {"query": "SELECT nope FROM orders"}, {"connection_id": saved_connection.id}, {}
    )
    assert not result["success"]
    assert result["error"].startswith("Query failed:")


@pytest.mark.asyncio
async def test_db_execute(saved_connection, target_engine):
    result = await DbExecuteActivity().run(
        {"query": "UPDATE orders SET status = :s WHERE status = 'pending' RETURNING id",
         "params": {"s": "done"}},
        {"connection_id": saved_connection.id},
        {},
    )
    assert result["success"], result["error"]
    assert sorted(r["id"] for r in result["data"]["returning"]) == [1, 2]
    assert result["data"]["statement_type"] == "write"
    assert await _count(target_engine, "status = 'done'") == 3


@pytest.mark.asyncio
async def test_db_execute_rows_affected(saved_connection):
    result = await DbExecuteActivity().run(
        {"query": "DELETE FROM orders WHERE status = :s", "params": {"s": "pending"}},
        {"connection_id": saved_connection.id},
        {},
    )
    assert result["success"], result["error"]
    assert result["data"]["rows_affected"] == 2


@pytest.mark.asyncio
async def test_db_execute_blocks_ddl_and_multi(saved_connection, target_engine):
    conn = {"connection_id": saved_connection.id}
    ddl = await DbExecuteActivity().run({"query": "DROP TABLE orders"}, conn, {})
    assert not ddl["success"] and "allow_ddl" in ddl["error"]
    multi = await DbExecuteActivity().run(
        {"query": "DELETE FROM orders; DELETE FROM orders"}, conn, {}
    )
    assert not multi["success"]
    assert await _count(target_engine) == 3

    allowed = await DbExecuteActivity().run(
        {"query": "CREATE TABLE extra (id INTEGER)", "allow_ddl": "true"}, conn, {}
    )
    assert allowed["success"], allowed["error"]


@pytest.mark.asyncio
async def test_db_insert_rows(saved_connection, target_engine):
    conn = {"connection_id": saved_connection.id}
    result = await DbInsertRowsActivity().run(
        {"table": "orders", "rows": [{"id": 10, "status": "new"}, {"id": 11, "qty": 4}]},
        conn,
        {},
    )
    assert result["success"], result["error"]
    assert result["data"] == {"inserted_count": 2, "input_count": 2}

    dup = await DbInsertRowsActivity().run(
        {"table": "orders", "rows": [{"id": 10, "status": "x"}]}, conn, {}
    )
    assert not dup["success"]

    ignored = await DbInsertRowsActivity().run(
        {"table": "orders", "rows": '[{"id": 10, "status": "x"}, {"id": 12, "status": "y"}]',
         "on_conflict": "ignore"},
        conn,
        {},
    )
    assert ignored["success"], ignored["error"]
    assert ignored["data"]["inserted_count"] == 1

    upsert = await DbInsertRowsActivity().run(
        {"table": "orders", "rows": [{"id": 10, "status": "upd"}],
         "on_conflict": "update", "conflict_columns": "id"},
        conn,
        {},
    )
    assert upsert["success"], upsert["error"]
    assert await _count(target_engine, "id = 10 AND status = 'upd'") == 1


@pytest.mark.asyncio
async def test_db_insert_rows_is_atomic(saved_connection, target_engine):
    result = await DbInsertRowsActivity().run(
        {"table": "orders", "rows": [{"id": 20}, {"id": 1}]},  # id 1 already exists
        {"connection_id": saved_connection.id},
        {},
    )
    assert not result["success"]
    assert await _count(target_engine, "id = 20") == 0


@pytest.mark.asyncio
async def test_db_update_and_delete_rows(saved_connection, target_engine):
    conn = {"connection_id": saved_connection.id}
    updated = await DbUpdateRowsActivity().run(
        {"table": "orders", "values": {"qty": 0}, "where": '{"id": [1, 2]}'}, conn, {}
    )
    assert updated["success"], updated["error"]
    assert updated["data"]["rows_affected"] == 2

    no_where = await DbDeleteRowsActivity().run({"table": "orders", "where": {}}, conn, {})
    assert not no_where["success"]
    assert await _count(target_engine) == 3

    bad_table = await DbDeleteRowsActivity().run(
        {"table": "orders; DROP TABLE orders", "where": {"id": 1}}, conn, {}
    )
    assert not bad_table["success"]

    deleted = await DbDeleteRowsActivity().run(
        {"table": "orders", "where": {"status": "done"}}, conn, {}
    )
    assert deleted["success"], deleted["error"]
    assert deleted["data"]["rows_affected"] == 1
    assert await _count(target_engine) == 2


@pytest.mark.asyncio
async def test_db_connection_create_reuse_and_saved(meta_session, monkeypatch):
    monkeypatch.setattr(db_client, "create_engine_for", _throwaway_engine)
    monkeypatch.setattr(db_client, "verify", _fake_verify)

    inputs = {
        "connection_name": "shop",
        "host": "dbhost",
        "database": "shop",
        "username": "u",
        "password": "s3cret",
    }
    first = await DbConnectionActivity().run(inputs, {}, {})
    assert first["success"], first["error"]
    data = first["data"]
    assert data["reused"] is False
    assert data["db_type"] == "postgresql" and data["port"] == 5432
    assert "password" not in data and "password_encrypted" not in data

    second = await DbConnectionActivity().run({**inputs, "password": "new"}, {}, {})
    assert second["success"], second["error"]
    assert second["data"]["reused"] is True
    assert second["data"]["connection_id"] == data["connection_id"]

    saved = await DbConnectionActivity().run({"connection_id": data["connection_id"]}, {}, {})
    assert saved["success"], saved["error"]
    assert saved["data"]["connection_id"] == data["connection_id"]


@pytest.mark.asyncio
async def test_db_connection_bad_login_persists_nothing(meta_session, monkeypatch):
    async def failing_verify(engine, timeout_seconds=10):
        raise RuntimeError("password authentication failed for 'topsecret'")

    monkeypatch.setattr(db_client, "create_engine_for", _throwaway_engine)
    monkeypatch.setattr(db_client, "verify", failing_verify)

    result = await DbConnectionActivity().run(
        {"connection_name": "x", "host": "h", "database": "d", "username": "u",
         "password": "topsecret"},
        {},
        {},
    )
    assert not result["success"]
    assert "topsecret" not in result["error"]
    async with meta_session() as db:
        assert (await db.execute(text("SELECT COUNT(*) FROM db_connections"))).scalar() == 0


@pytest.mark.asyncio
async def test_db_connection_missing_fields():
    result = await DbConnectionActivity().run({"host": "h"}, {}, {})
    assert not result["success"]
    assert "connection_name" in result["error"]


async def _fake_verify(engine, timeout_seconds=10):
    return "16.0"


def _throwaway_engine(conn, database=None):
    return create_async_engine("sqlite+aiosqlite://")


# ---------------------------------------------------------------------------
# Graph validation / connection lookup
# ---------------------------------------------------------------------------


def _workflow(query: str = "SELECT 1", with_conn: bool = True, explicit: bool = False):
    nodes = [{"id": "q", "type": "db_query",
              "data": {"input": {"query": query}, "config": (
                  {"connection_id": 5} if explicit else {})}}]
    edges = []
    if with_conn:
        nodes.insert(0, {"id": "c", "type": "db_connection", "data": {}})
        edges.append({"source": "c", "target": "q"})
    return {"nodes": nodes, "edges": edges}


def test_find_db_connection_node():
    assert find_db_connection_node(_workflow(), "q") == "c"
    assert find_db_connection_node(_workflow(with_conn=False), "q") is None


def test_validate_db_dependencies():
    validate_db_connection_dependencies(_workflow())
    validate_db_connection_dependencies(_workflow(with_conn=False, explicit=True))

    with pytest.raises(WorkflowValidationError, match="db_connection"):
        validate_db_connection_dependencies(_workflow(with_conn=False))

    with pytest.raises(WorkflowValidationError, match="params"):
        validate_db_connection_dependencies(
            _workflow(query="SELECT * FROM t WHERE id = {{prev.data.id}}")
        )


def test_validate_db_template_in_fields():
    workflow = _workflow()
    workflow["nodes"][1]["data"] = {
        "fields": [{"id": "query", "value": "DELETE FROM t WHERE id = {{x}}"}],
    }
    with pytest.raises(WorkflowValidationError):
        validate_db_connection_dependencies(workflow)


def test_validate_ignores_non_db_workflows():
    validate_db_connection_dependencies(
        {"nodes": [{"id": "a", "type": "s3_upload", "data": {}}], "edges": []}
    )
