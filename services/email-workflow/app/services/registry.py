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
from app.activities.email_search import EmailSearchActivity
from app.activities.email_reply import EmailReplyActivity
from app.activities.email_forward import EmailForwardActivity
from app.activities.email_move import EmailMoveActivity
from app.activities.email_delete import EmailDeleteActivity
from app.activities.pan_verification import PANVerificationActivity
from app.activities.s3 import (
    S3ConnectionActivity,
    S3CopyObjectActivity,
    S3DeleteObjectActivity,
    S3DownloadActivity,
    S3GetObjectActivity,
    S3ListObjectsActivity,
    S3PresignedUrlActivity,
    S3UploadActivity,
)
from app.activities.http_request import HttpApiRequestActivity
from app.activities.browser_activities.browser_open import BrowserOpenActivity 
from app.activities.browser_activities.browser_navigate import BrowserNavigateActivity
from app.activities.browser_activities.browser_click import BrowserClickActivity
from app.activities.browser_activities.browser_type import BrowserTypeActivity
from app.activities.browser_activities.browser_find_element import BrowserFindElementActivity
from app.activities.browser_activities.browser_double_click import BrowserDoubleClickActivity
from app.activities.browser_activities.browser_clear_text import BrowserClearTextActivity
from app.activities.browser_activities.browser_get_text import BrowserGetTextActivity



ACTIVITY_REGISTRY: dict[str, type[BaseActivity]] = {
    "http_api_request": HttpApiRequestActivity,
    "invoice_extraction": InvoiceActivity,
    "email_connection": EmailConnectionActivity,
    "email_send": EmailActivity,
    "email_receive": EmailReceiveActivity,
    "outlook_email_receive": OutlookEmailReceiveActivity,
    "pan_verification": PANVerificationActivity,
    "outlook_email_send": OutlookEmailSendActivity,
    "document_router": DocumentRouterActivity,
    "attachment_selector": AttachmentSelectorActivity,
    
    "aadhar": AadharActivity,
    "pan": PANVerificationActivity,
    "email_search": EmailSearchActivity,
    "email_reply": EmailReplyActivity,
    "email_forward": EmailForwardActivity,
    "email_move": EmailMoveActivity,
    "email_delete": EmailDeleteActivity,

    "s3_connection": S3ConnectionActivity,
    "s3_upload": S3UploadActivity,
    "s3_download": S3DownloadActivity,
    "s3_list_objects": S3ListObjectsActivity,
    "s3_delete_object": S3DeleteObjectActivity,
    "s3_create_presigned_url": S3PresignedUrlActivity,
    "s3_get_object": S3GetObjectActivity,
    "s3_copy_object": S3CopyObjectActivity,

    "browser_open": BrowserOpenActivity,
    "browser_navigate": BrowserNavigateActivity,
    "browser_click": BrowserClickActivity,
    "browser_type": BrowserTypeActivity,
    "browser_find_element": BrowserFindElementActivity,
    "browser_double_click": BrowserDoubleClickActivity,
    "browser_clear_text": BrowserClearTextActivity,
    "browser_get_text": BrowserGetTextActivity,
    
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
