"""Tests for the email workflow routes."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.anyio
async def test_hello_email_workflow(client: AsyncClient):
    """GET /email/hello returns the 'Hello Email workflow' greeting."""
    response = await client.get("/email/hello")
    assert response.status_code == 200
    assert response.json() == {"message": "Hello Email workflow"}


@pytest.mark.anyio
async def test_list_email_connections_empty(client: AsyncClient):
    """GET /email/ returns an empty list when no connections exist."""
    response = await client.get("/email/")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.anyio
async def test_create_email_connection(client: AsyncClient):
    """POST /email/ creates a new email connection."""
    payload = {
        "owner_email": "owner@test.com",
        "connection_name": "My Gmail",
        "email_address": "inbox@test.com",
        "provider": "gmail",
    }
    response = await client.post("/email/", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["owner_email"] == "owner@test.com"
    assert data["connection_name"] == "My Gmail"
    assert data["email_address"] == "inbox@test.com"
    assert data["provider"] == "gmail"
    assert data["id"] is not None


@pytest.mark.anyio
async def test_list_email_connections_after_create(client: AsyncClient):
    """GET /email/ returns created connections."""
    payload = {
        "owner_email": "owner@test.com",
        "email_address": "inbox@test.com",
    }
    await client.post("/email/", json=payload)

    response = await client.get("/email/")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["email_address"] == "inbox@test.com"
