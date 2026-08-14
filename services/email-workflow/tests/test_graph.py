"""Tests for the generic graph validator / execution-order computation."""

from __future__ import annotations

import pytest

from app.services.graph import (
    WorkflowValidationError,
    compute_execution_order,
    validate_workflow_definition,
)

KNOWN_TYPES = {"invoice_extraction", "email_send"}


def _linear_workflow() -> dict:
    return {
        "nodes": [
            {"id": "invoice_1", "type": "invoice_extraction", "data": {}},
            {"id": "email_1", "type": "email_send", "data": {}},
        ],
        "edges": [{"source": "invoice_1", "target": "email_1"}],
    }


def test_compute_execution_order_linear():
    order = compute_execution_order(_linear_workflow())
    assert order == ["invoice_1", "email_1"]


def test_execution_order_is_edge_derived_not_array_order():
    workflow = _linear_workflow()
    # Reverse node array order — edges must still win.
    workflow["nodes"] = list(reversed(workflow["nodes"]))
    order = compute_execution_order(workflow)
    assert order == ["invoice_1", "email_1"]


def test_validate_workflow_definition_success():
    order = validate_workflow_definition(_linear_workflow(), KNOWN_TYPES)
    assert order == ["invoice_1", "email_1"]


def test_validate_rejects_empty_nodes():
    with pytest.raises(WorkflowValidationError):
        validate_workflow_definition({"nodes": [], "edges": []}, KNOWN_TYPES)


def test_validate_rejects_missing_type():
    workflow = {"nodes": [{"id": "n1"}], "edges": []}
    with pytest.raises(WorkflowValidationError):
        validate_workflow_definition(workflow, KNOWN_TYPES)


def test_validate_rejects_unknown_activity_type():
    workflow = {"nodes": [{"id": "n1", "type": "unknown_type"}], "edges": []}
    with pytest.raises(WorkflowValidationError):
        validate_workflow_definition(workflow, KNOWN_TYPES)


def test_validate_rejects_edge_with_unknown_source():
    workflow = _linear_workflow()
    workflow["edges"] = [{"source": "ghost", "target": "email_1"}]
    with pytest.raises(WorkflowValidationError):
        validate_workflow_definition(workflow, KNOWN_TYPES)


def test_validate_rejects_cycle():
    workflow = {
        "nodes": [
            {"id": "a", "type": "invoice_extraction"},
            {"id": "b", "type": "email_send"},
        ],
        "edges": [
            {"source": "a", "target": "b"},
            {"source": "b", "target": "a"},
        ],
    }
    with pytest.raises(WorkflowValidationError):
        validate_workflow_definition(workflow, KNOWN_TYPES)


def test_validate_rejects_multiple_nodes_without_edges():
    workflow = {
        "nodes": [
            {"id": "a", "type": "invoice_extraction"},
            {"id": "b", "type": "email_send"},
        ],
        "edges": [],
    }
    with pytest.raises(WorkflowValidationError):
        validate_workflow_definition(workflow, KNOWN_TYPES)
