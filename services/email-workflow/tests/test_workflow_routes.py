"""Tests for the generic workflow routes (create/get/run)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

WORKFLOW_JSON = {
    "nodes": [
        {
            "id": "invoice_1",
            "type": "invoice_extraction",
            "data": {"label": "Invoice Extraction", "input": {"file_url": "http://files/invoice.pdf"}, "config": {}},
        },
        {
            "id": "email_1",
            "type": "email_send",
            "data": {
                "label": "Send Email",
                "config": {"to": "manager@example.com", "subject": "Invoice Processed"},
            },
        },
    ],
    "edges": [{"source": "invoice_1", "target": "email_1"}],
}


class _FakeHandle:
    first_execution_run_id = "run-abc"


class _FakeTemporalClient:
    async def start_workflow(self, *args, **kwargs):
        return _FakeHandle()


@pytest.mark.anyio
async def test_create_workflow(client: AsyncClient):
    payload = {"workflow_name": "Invoice To Email", "workflow_json": WORKFLOW_JSON}
    response = await client.post("/workflows/", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["workflow_name"] == "Invoice To Email"
    assert data["version"] == 1
    assert data["status"] == "DRAFT"
    assert "email_connection_id" not in data


@pytest.mark.anyio
async def test_create_workflow_rejects_invalid_graph(client: AsyncClient):
    payload = {"workflow_name": "Bad Workflow", "workflow_json": {"nodes": [], "edges": []}}
    response = await client.post("/workflows/", json=payload)
    assert response.status_code == 400


@pytest.mark.anyio
async def test_create_workflow_rejects_unknown_activity_type(client: AsyncClient):
    bad_json = {"nodes": [{"id": "n1", "type": "not_registered"}], "edges": []}
    payload = {"workflow_name": "Bad Type", "workflow_json": bad_json}
    response = await client.post("/workflows/", json=payload)
    assert response.status_code == 400


@pytest.mark.anyio
async def test_get_workflow(client: AsyncClient):
    create = await client.post("/workflows/", json={"workflow_name": "Wf1", "workflow_json": WORKFLOW_JSON})
    workflow_id = create.json()["id"]

    response = await client.get(f"/workflows/{workflow_id}")
    assert response.status_code == 200
    assert response.json()["id"] == workflow_id


@pytest.mark.anyio
async def test_get_workflow_not_found(client: AsyncClient):
    response = await client.get("/workflows/999999")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_run_workflow_starts_temporal(client: AsyncClient, monkeypatch):
    create = await client.post("/workflows/", json={"workflow_name": "RunMe", "workflow_json": WORKFLOW_JSON})
    workflow_id = create.json()["id"]

    async def fake_get_client():
        return _FakeTemporalClient()

    monkeypatch.setattr("app.temporal.client.get_temporal_client", fake_get_client)

    response = await client.post(f"/workflows/{workflow_id}/run")
    assert response.status_code == 202
    data = response.json()
    assert data["workflow_id"] == workflow_id
    assert data["status"] == "RUNNING"
    assert data["execution_id"].startswith("exec_")
    assert data["temporal_workflow_id"] == f"workflow_{workflow_id}_{data['execution_id']}"


@pytest.mark.anyio
async def test_run_workflow_not_found(client: AsyncClient):
    response = await client.post("/workflows/999999/run")
    assert response.status_code == 404
