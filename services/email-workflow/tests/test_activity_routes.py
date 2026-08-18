"""Tests for the activity catalog routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_list_activities_empty(client: AsyncClient):
    """GET /activities/ returns an empty list when no activities exist."""
    response = await client.get("/activities/")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.anyio
async def test_create_activity(client: AsyncClient):
    """POST /activities/ creates a new activity catalog entry."""
    payload = {
        "activity_key": "email_send",
        "activity_name": "Send Email",
        "category": "COMMUNICATION",
        "description": "Sends an email using a stored connection.",
    }
    response = await client.post("/activities/", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["activity_key"] == "email_send"
    assert data["activity_name"] == "Send Email"
    assert data["category"] == "COMMUNICATION"
    assert data["is_active"] is True
    assert data["id"] is not None


@pytest.mark.anyio
async def test_list_activities_after_create(client: AsyncClient):
    """GET /activities/ returns created activities."""
    payload = {
        "activity_key": "invoice_extraction",
        "activity_name": "Invoice Extraction",
        "category": "AI_DOCUMENT",
    }
    await client.post("/activities/", json=payload)

    response = await client.get("/activities/")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["activity_key"] == "invoice_extraction"
    assert data[0]["fields"] == []


@pytest.mark.anyio
async def test_create_duplicate_activity_conflict(client: AsyncClient):
    """POST /activities/ rejects a duplicate activity_key with 409."""
    payload = {
        "activity_key": "email_send",
        "activity_name": "Send Email",
        "category": "COMMUNICATION",
    }
    first = await client.post("/activities/", json=payload)
    assert first.status_code == 201

    second = await client.post("/activities/", json=payload)
    assert second.status_code == 409


@pytest.mark.anyio
async def test_get_activity_by_key_not_found(client: AsyncClient):
    """GET /activities/{activity_key} returns 404 for an unknown key."""
    response = await client.get("/activities/does_not_exist")
    assert response.status_code == 404


@pytest.mark.anyio
async def test_get_activity_by_key_success(client: AsyncClient):
    """GET /activities/{activity_key} returns a created activity."""
    payload = {
        "activity_key": "invoice_extraction",
        "activity_name": "Invoice Extraction",
        "category": "AI_DOCUMENT",
        "description": "Extract structured information from an invoice",
        "version": "1.0",
        "executor_type": "temporal",
        "is_active": True,
    }
    created = await client.post("/activities/", json=payload)
    assert created.status_code == 201

    response = await client.get("/activities/invoice_extraction")
    assert response.status_code == 200
    data = response.json()
    assert data["activity_key"] == "invoice_extraction"
    assert data["activity_name"] == "Invoice Extraction"
    assert data["fields"] == []


@pytest.mark.anyio
async def test_email_activity_includes_connection_fields(client: AsyncClient):
    """GET /activities/{activity_key} exposes its connection form fields."""
    payload = {
        "activity_key": "email_send",
        "activity_name": "Send Email",
        "category": "COMMUNICATION",
    }
    created = await client.post("/activities/", json=payload)
    assert created.status_code == 201

    response = await client.get("/activities/email_send")
    assert response.status_code == 200
    assert response.json()["fields"] == [
        "owner_email",
        "connection_name",
        "email_address",
        "provider",
    ]


