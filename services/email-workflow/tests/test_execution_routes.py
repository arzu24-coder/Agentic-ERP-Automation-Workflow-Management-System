"""Tests for the workflow execution status route."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

WORKFLOW_JSON = {
    "nodes": [
        {"id": "invoice_1", "type": "invoice_extraction", "data": {"input": {"file_url": "x"}}},
        {"id": "email_1", "type": "email_send", "data": {"config": {"to": "a@b.com", "subject": "s"}}},
    ],
    "edges": [{"source": "invoice_1", "target": "email_1"}],
}


@pytest.mark.anyio
async def test_get_execution_not_found(client: AsyncClient):
    response = await client.get("/executions/exec_doesnotexist")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_get_execution_after_run(client: AsyncClient, monkeypatch):
    create = await client.post("/workflows/", json={"workflow_name": "ExecWf", "workflow_json": WORKFLOW_JSON})
    workflow_id = create.json()["id"]

    class _FakeHandle:
        first_execution_run_id = "run-xyz"

    class _FakeTemporalClient:
        async def start_workflow(self, *args, **kwargs):
            return _FakeHandle()

    async def fake_get_client():
        return _FakeTemporalClient()

    monkeypatch.setattr("app.temporal.client.get_temporal_client", fake_get_client)

    run_response = await client.post(f"/workflows/{workflow_id}/run")
    execution_id = run_response.json()["execution_id"]

    response = await client.get(f"/executions/{execution_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["execution_id"] == execution_id
    assert data["workflow_id"] == workflow_id
    assert data["status"] == "RUNNING"
    assert data["temporal_run_id"] == "run-xyz"
    assert data["activities"] == []
