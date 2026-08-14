"""End-to-end (in-process) integration test for the Invoice -> Email workflow.

Exercises the real graph executor + registry + template resolver, mocking
only the two external I/O boundaries: the Invoice Model Service HTTP call
and SMTP delivery.
"""

from __future__ import annotations

import pytest

from app.services.executor import execute_workflow

WORKFLOW_JSON = {
    "nodes": [
        {
            "id": "invoice_1",
            "type": "invoice_extraction",
            "data": {
                "label": "Invoice Extraction",
                "input": {"file_url": "http://files/invoice.pdf"},
                "config": {},
            },
        },
        {
            "id": "email_1",
            "type": "email_send",
            "data": {
                "label": "Send Email",
                "config": {
                    "connection_id": None,
                    "to": "manager@example.com",
                    "subject": "Invoice Processed",
                    "body_template": (
                        "Invoice {{invoice_1.data.invoice_number}} was processed successfully. "
                        "Vendor: {{invoice_1.data.vendor_name}}. "
                        "Total Amount: {{invoice_1.data.total_amount}}"
                    ),
                },
            },
        },
    ],
    "edges": [{"source": "invoice_1", "target": "email_1"}],
}


@pytest.mark.anyio
async def test_invoice_to_email_workflow_completes(monkeypatch):
    async def fake_extract(self, *, file_url, file_name=None):
        return {
            "invoice_number": "INV-1001",
            "invoice_date": "2026-01-01",
            "vendor_name": "ABC Pvt Ltd",
            "total_amount": 50000,
        }

    sent: dict = {}

    async def fake_send_email(*, to, subject, body, connection=None):
        sent.update(to=to, subject=subject, body=body)
        return "msg-abc"

    monkeypatch.setattr("app.activities.invoice.InvoiceModelClient.extract", fake_extract)
    monkeypatch.setattr("app.activities.email.send_email", fake_send_email)

    context = await execute_workflow(WORKFLOW_JSON)

    assert context["invoice_1"]["success"] is True
    assert context["invoice_1"]["data"] == {
        "invoice_number": "INV-1001",
        "invoice_date": "2026-01-01",
        "vendor_name": "ABC Pvt Ltd",
        "total_amount": 50000,
    }

    assert context["email_1"]["success"] is True
    assert context["email_1"]["data"]["message_id"] == "msg-abc"

    assert sent["body"] == (
        "Invoice INV-1001 was processed successfully. Vendor: ABC Pvt Ltd. Total Amount: 50000"
    )


@pytest.mark.anyio
async def test_email_not_executed_when_invoice_fails(monkeypatch):
    async def fake_extract(self, *, file_url, file_name=None):
        raise RuntimeError("model unavailable")

    email_called = False

    async def fake_send_email(*, to, subject, body, connection=None):
        nonlocal email_called
        email_called = True
        return "should-not-happen"

    monkeypatch.setattr("app.activities.invoice.InvoiceModelClient.extract", fake_extract)
    monkeypatch.setattr("app.activities.email.send_email", fake_send_email)

    context = await execute_workflow(WORKFLOW_JSON)

    assert context["invoice_1"]["success"] is False
    assert "email_1" not in context
    assert email_called is False
