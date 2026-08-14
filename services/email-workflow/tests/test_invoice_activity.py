"""Tests for the InvoiceActivity adapter (mocks the external model service)."""

from __future__ import annotations

import pytest

from app.activities.invoice import InvoiceActivity


@pytest.mark.anyio
async def test_invoice_activity_normalizes_result(monkeypatch):
    async def fake_extract(self, *, file_url, file_name=None):
        return {
            "data": {
                "invoice_number": "INV-1001",
                "invoice_date": "2026-01-01",
                "vendor_name": "ABC Pvt Ltd",
                "total_amount": 50000,
            }
        }

    monkeypatch.setattr("app.activities.invoice.InvoiceModelClient.extract", fake_extract)

    activity = InvoiceActivity(model_url="http://invoice-service/process")
    result = await activity.run(
        {"file_url": "http://files/invoice.pdf", "file_name": "invoice.pdf"}, {}, {}
    )

    assert result["success"] is True
    assert result["data"]["invoice_number"] == "INV-1001"
    assert result["data"]["total_amount"] == 50000
    assert result["metadata"]["activity"] == "invoice_extraction"
    assert result["error"] is None


@pytest.mark.anyio
async def test_invoice_activity_normalizes_flat_result(monkeypatch):
    """The model service may also return a flat (non-nested) payload."""

    async def fake_extract(self, *, file_url, file_name=None):
        return {"invoice_number": "INV-2002", "vendor_name": "XYZ", "total_amount": 1000}

    monkeypatch.setattr("app.activities.invoice.InvoiceModelClient.extract", fake_extract)

    activity = InvoiceActivity(model_url="http://invoice-service/process")
    result = await activity.run({"file_url": "http://files/invoice.pdf"}, {}, {})

    assert result["success"] is True
    assert result["data"]["invoice_number"] == "INV-2002"


@pytest.mark.anyio
async def test_invoice_activity_missing_file_url():
    activity = InvoiceActivity(model_url="http://invoice-service/process")
    result = await activity.run({}, {}, {})
    assert result["success"] is False
    assert "file_url" in result["error"]


@pytest.mark.anyio
async def test_invoice_activity_model_service_error(monkeypatch):
    async def fake_extract(self, *, file_url, file_name=None):
        raise RuntimeError("connection refused")

    monkeypatch.setattr("app.activities.invoice.InvoiceModelClient.extract", fake_extract)

    activity = InvoiceActivity(model_url="http://invoice-service/process")
    result = await activity.run({"file_url": "http://files/invoice.pdf"}, {}, {})

    assert result["success"] is False
    assert "connection refused" in result["error"]
