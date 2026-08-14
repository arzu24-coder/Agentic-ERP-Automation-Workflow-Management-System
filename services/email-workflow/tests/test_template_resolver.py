"""Tests for the reusable {{node.data.field}} template/variable resolver."""

from __future__ import annotations

from app.services.template import resolve_path, resolve_template, resolve_value


def test_resolve_path_nested():
    context = {"invoice_1": {"data": {"nested": {"field": "value"}}}}
    assert resolve_path(context, "invoice_1.data.nested.field") == "value"


def test_resolve_path_missing_returns_none():
    context = {"invoice_1": {"data": {}}}
    assert resolve_path(context, "invoice_1.data.missing") is None
    assert resolve_path(context, "unknown_node.data.field") is None


def test_resolve_template_single_variable():
    context = {"invoice_1": {"data": {"invoice_number": "INV-1001"}}}
    result = resolve_template("Invoice {{invoice_1.data.invoice_number}} processed", context)
    assert result == "Invoice INV-1001 processed"


def test_resolve_template_multiple_variables():
    context = {
        "invoice_1": {
            "data": {"invoice_number": "INV-1001", "vendor_name": "ABC Pvt Ltd", "total_amount": 50000}
        }
    }
    template = (
        "Invoice {{invoice_1.data.invoice_number}} was processed successfully. "
        "Vendor: {{invoice_1.data.vendor_name}}. Total Amount: {{invoice_1.data.total_amount}}"
    )
    result = resolve_template(template, context)
    assert result == "Invoice INV-1001 was processed successfully. Vendor: ABC Pvt Ltd. Total Amount: 50000"


def test_resolve_value_recurses_into_dicts_and_lists():
    context = {"invoice_1": {"data": {"invoice_number": "INV-1001"}}}
    value = {
        "subject": "Invoice {{invoice_1.data.invoice_number}}",
        "tags": ["ref-{{invoice_1.data.invoice_number}}"],
        "count": 3,
    }
    resolved = resolve_value(value, context)
    assert resolved == {
        "subject": "Invoice INV-1001",
        "tags": ["ref-INV-1001"],
        "count": 3,
    }
