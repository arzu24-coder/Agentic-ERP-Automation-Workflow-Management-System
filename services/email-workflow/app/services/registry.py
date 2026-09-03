"""Central, trusted Activity Registry.

Maps ``activity_key`` (from workflow node ``type``) to the activity class
that implements it. The graph executor / Temporal dispatcher resolve
activities ONLY through this registry — arbitrary user-supplied code is
never imported or executed.

Extend this dict (and the DB activity catalog) to add new activity types
(e.g. ``insurance_extraction``, ``if``, ``loop``) without redesigning the
workflow engine.
"""

from __future__ import annotations

from app.activities.base import BaseActivity
from app.activities.email import EmailActivity
from app.activities.email_receive import EmailReceiveActivity
from app.activities.invoice import InvoiceActivity
from app.activities.outlook_email_receive import OutlookEmailReceiveActivity
from app.activities.outlook_email_send import OutlookEmailSendActivity
from app.activities.document_router import DocumentRouterActivity
from app.activities.attachment_selector import AttachmentSelectorActivity
from app.activities.email_connection import EmailConnectionActivity
from app.activities.aadhar import AadharActivity
from app.activities.gmail_search import GmailSearchActivity
from app.activities.gmail_reply import GmailReplyActivity
from app.activities.gmail_forward import GmailForwardActivity
from app.activities.gmail_move import GmailMoveActivity
from app.activities.gmail_delete import GmailDeleteActivity

ACTIVITY_REGISTRY: dict[str, type[BaseActivity]] = {
    "invoice_extraction": InvoiceActivity,
    "email_connection": EmailConnectionActivity,
    "email_send": EmailActivity,
    "email_receive": EmailReceiveActivity,
    "outlook_email_receive": OutlookEmailReceiveActivity,
    "outlook_email_send": OutlookEmailSendActivity,
    "document_router": DocumentRouterActivity,
    "attachment_selector": AttachmentSelectorActivity,
    "aadhar": AadharActivity,
    "gmail_search": GmailSearchActivity,
    "gmail_reply": GmailReplyActivity,
    "gmail_forward": GmailForwardActivity,
    "gmail_move": GmailMoveActivity,
    "gmail_delete": GmailDeleteActivity,
}


def is_registered(activity_key: str) -> bool:
    return activity_key in ACTIVITY_REGISTRY


def get_activity(activity_key: str) -> BaseActivity:
    """Instantiate the registered activity for *activity_key*.

    Raises ``KeyError`` if the type isn't a trusted, registered activity.
    """
    activity_cls = ACTIVITY_REGISTRY.get(activity_key)
    if activity_cls is None:
        raise KeyError(f"No activity registered for type '{activity_key}'")
    return activity_cls()


def registered_types() -> set[str]:
    return set(ACTIVITY_REGISTRY.keys())
