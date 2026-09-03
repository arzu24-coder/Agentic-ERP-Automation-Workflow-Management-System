"""Tests for the central Activity Registry."""

from __future__ import annotations

import pytest

from app.activities.email import EmailActivity
from app.activities.email_receive import EmailReceiveActivity
from app.activities.invoice import InvoiceActivity
from app.activities.outlook_email_receive import OutlookEmailReceiveActivity
from app.services.registry import ACTIVITY_REGISTRY, get_activity, is_registered, registered_types


def test_registry_contains_invoice_send_and_receive():
    assert ACTIVITY_REGISTRY["invoice_extraction"] is InvoiceActivity
    assert ACTIVITY_REGISTRY["email_send"] is EmailActivity
    assert ACTIVITY_REGISTRY["email_receive"] is EmailReceiveActivity
    assert ACTIVITY_REGISTRY["outlook_email_receive"] is OutlookEmailReceiveActivity


def test_is_registered():
    assert is_registered("invoice_extraction") is True
    assert is_registered("does_not_exist") is False


def test_get_activity_returns_instance():
    instance = get_activity("email_send")
    assert isinstance(instance, EmailActivity)


def test_get_receive_activity_returns_instance():
    assert isinstance(get_activity("email_receive"), EmailReceiveActivity)


def test_get_outlook_receive_activity_returns_instance():
    assert isinstance(get_activity("outlook_email_receive"), OutlookEmailReceiveActivity)


def test_get_activity_unknown_raises_keyerror():
    with pytest.raises(KeyError):
        get_activity("does_not_exist")


def test_registered_types_matches_registry_keys():
    assert registered_types() == set(ACTIVITY_REGISTRY.keys())
    assert {
        "invoice_extraction",
        "email_send",
        "email_receive",
        "outlook_email_receive",
    }.issubset(registered_types())


def test_registry_contains_gmail_activities():
    for key in ("gmail_search", "gmail_reply", "gmail_forward", "gmail_move", "gmail_delete"):
        assert is_registered(key) is True
        assert get_activity(key).activity_key == key
