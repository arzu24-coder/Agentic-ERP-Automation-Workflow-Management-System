"""Tests for the central Activity Registry."""

from __future__ import annotations

import pytest

from app.activities.email import EmailActivity
from app.activities.invoice import InvoiceActivity
from app.services.registry import ACTIVITY_REGISTRY, get_activity, is_registered, registered_types


def test_registry_contains_invoice_and_email():
    assert ACTIVITY_REGISTRY["invoice_extraction"] is InvoiceActivity
    assert ACTIVITY_REGISTRY["email_send"] is EmailActivity


def test_is_registered():
    assert is_registered("invoice_extraction") is True
    assert is_registered("does_not_exist") is False


def test_get_activity_returns_instance():
    instance = get_activity("email_send")
    assert isinstance(instance, EmailActivity)


def test_get_activity_unknown_raises_keyerror():
    with pytest.raises(KeyError):
        get_activity("does_not_exist")


def test_registered_types_matches_registry_keys():
    assert registered_types() == {"invoice_extraction", "email_send"}
