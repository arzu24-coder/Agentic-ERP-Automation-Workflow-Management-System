"""Tests for isolated Phase 3 activity catalog model/service behavior."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.models.activity import WorkflowActivity
from app.models.email import EmailConnection
from app.services import activity as activity_service


class _FakeScalarResult:
    def all(self):
        return []


class _FakeExecuteResult:
    def scalars(self):
        return _FakeScalarResult()

    def scalar_one_or_none(self):
        return None


class _FakeSession:
    def __init__(self) -> None:
        self.sql = ""

    async def execute(self, statement):
        self.sql = str(
            statement.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        )
        return _FakeExecuteResult()


@pytest.mark.anyio
async def test_list_activities_queries_workflow_activities_table():
    session = _FakeSession()

    await activity_service.list_activities(session)

    assert "workflow_activities" in session.sql
    assert " from activities" not in session.sql.lower()


@pytest.mark.anyio
async def test_get_activity_by_key_queries_workflow_activities_table():
    session = _FakeSession()

    with pytest.raises(HTTPException):
        await activity_service.get_activity_by_key(session, "invoice_extraction")

    assert "workflow_activities" in session.sql
    assert "activity_key" in session.sql


def test_workflow_activity_model_points_to_new_table():
    assert WorkflowActivity.__tablename__ == "workflow_activities"
    expected_columns = {
        "id",
        "activity_key",
        "activity_name",
        "category",
        "description",
        "version",
        "executor_type",
        "input_schema",
        "output_schema",
        "config_schema",
        "is_active",
        "created_by",
        "updated_by",
        "created_at",
        "updated_at",
    }
    assert expected_columns.issubset(set(WorkflowActivity.__table__.columns.keys()))


def test_email_connection_model_unchanged_table_name():
    assert EmailConnection.__tablename__ == "email_connections"
