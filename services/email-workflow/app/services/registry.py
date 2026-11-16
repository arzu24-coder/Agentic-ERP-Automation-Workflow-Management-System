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
from app.activities.email_mark_read import EmailMarkReadActivity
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
from app.activities.pdf_activities.add_pages import AddPagesActivity
from app.activities.pdf_activities.compress_pdf import CompressPdfActivity
from app.activities.pdf_activities.convert_pdf import ConvertPdfActivity
from app.activities.pdf_activities.create_pdf import CreatePdfActivity
from app.activities.pdf_activities.delete_pages import DeletePagesActivity
from app.activities.pdf_activities.digital_signature import DigitalSignatureActivity
from app.activities.pdf_activities.get_pdf_metadata import GetPdfMetadataActivity
from app.activities.pdf_activities.merge_pdf import MergePdfActivity
from app.activities.pdf_activities.pdf_to_excel import PdfToExcelActivity
from app.activities.pdf_activities.pdf_to_image import PdfToImageActivity
from app.activities.pdf_activities.pdf_to_word import PdfToWordActivity
from app.activities.pdf_activities.protect_pdf import ProtectPdfActivity
from app.activities.pdf_activities.search_pdf import SearchPdfActivity
from app.activities.pdf_activities.split_pdf import SplitPdfActivity
from app.activities.pdf_activities.stamp_pdf import StampPdfActivity
from app.activities.pdf_activities.unlock_pdf import UnlockPdfActivity
from app.activities.pdf_activities.watermark_pdf import WatermarkPdfActivity
from app.activities.pdf_activities.word_to_pdf import WordToPdfActivity
from app.activities.browser_activities.browser_open import BrowserOpenActivity 
from app.activities.browser_activities.browser_navigate import BrowserNavigateActivity
from app.activities.browser_activities.browser_click import BrowserClickActivity
from app.activities.browser_activities.browser_type import BrowserTypeActivity
from app.activities.browser_activities.browser_find_element import BrowserFindElementActivity
from app.activities.browser_activities.browser_double_click import BrowserDoubleClickActivity
from app.activities.browser_activities.browser_clear_text import BrowserClearTextActivity
from app.activities.browser_activities.browser_get_text import BrowserGetTextActivity
from app.activities.browser_activities.browser_upload_file import BrowserUploadFileActivity
from app.activities.browser_activities.browser_download_file import BrowserDownloadFileActivity
from app.activities.browser_activities.browser_screenshot import BrowserScreenshotActivity
from app.activities.browser_activities.browser_hover import BrowserHoverActivity
from app.activities.browser_activities.browser_scroll import BrowserScrollActivity
from app.activities.browser_activities.browser_refresh import BrowserRefreshActivity
from app.activities.browser_activities.browser_back import BrowserBackActivity
from app.activities.browser_activities.browser_forward import BrowserForwardActivity
from app.activities.browser_activities.browser_get_attribute import BrowserGetAttributeActivity
from app.activities.browser_activities.browser_set_attribute import BrowserSetAttributeActivity
from app.activities.browser_activities.browser_select_dropdown import BrowserSelectDropdownActivity
from app.activities.browser_activities.browser_check_checkbox import BrowserCheckCheckboxActivity
from app.activities.browser_activities.browser_uncheck_checkbox import BrowserUncheckCheckboxActivity
from app.activities.browser_activities.browser_close import BrowserCloseActivity
from app.activities.database_activities import (
    DbConnectionActivity,
    DbDeleteRowsActivity,
    DbExecuteActivity,
    DbInsertRowsActivity,
    DbQueryActivity,
    DbUpdateRowsActivity,
)

# Variable Activities
from app.activities.variable_activities.declared_variable import DeclaredVariableActivity
from app.activities.variable_activities.get_variable import GetVariableActivity
from app.activities.variable_activities.set_variable import SetVariableActivity
from app.activities.variable_activities.increment_variable import IncrementVariableActivity
from app.activities.variable_activities.decrement_variable import DecrementVariableActivity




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
    "email_mark_read": EmailMarkReadActivity,

    "s3_connection": S3ConnectionActivity,
    "s3_upload": S3UploadActivity,
    "s3_download": S3DownloadActivity,
    "s3_list_objects": S3ListObjectsActivity,
    "s3_delete_object": S3DeleteObjectActivity,
    "s3_create_presigned_url": S3PresignedUrlActivity,
    "s3_presigned_url": S3PresignedUrlActivity,
    "s3_get_object": S3GetObjectActivity,
    "s3_copy_object": S3CopyObjectActivity,

    # PDF Activities
    "merge_pdf": MergePdfActivity,
    "split_pdf": SplitPdfActivity,
    "delete_pages": DeletePagesActivity,
    "add_pages": AddPagesActivity,
    "compress_pdf": CompressPdfActivity,
    "protect_pdf": ProtectPdfActivity,
    "unlock_pdf": UnlockPdfActivity,
    "convert_pdf": ConvertPdfActivity,
    "pdf_to_word": PdfToWordActivity,
    "pdf_to_excel": PdfToExcelActivity,
    "pdf_to_image": PdfToImageActivity,
    "word_to_pdf": WordToPdfActivity,
    "search_pdf": SearchPdfActivity,
    "get_pdf_metadata": GetPdfMetadataActivity,
    "digital_signature": DigitalSignatureActivity,
    "watermark_pdf": WatermarkPdfActivity,
    "stamp_pdf": StampPdfActivity,
    "create_pdf": CreatePdfActivity,

    #Browser
    "browser_open": BrowserOpenActivity,
    "browser_navigate": BrowserNavigateActivity,
    "browser_click": BrowserClickActivity,
    "browser_type": BrowserTypeActivity,
    "browser_find_element": BrowserFindElementActivity,
    "browser_double_click": BrowserDoubleClickActivity,
    "browser_clear_text": BrowserClearTextActivity,
    "browser_get_text": BrowserGetTextActivity,
    "browser_upload_file": BrowserUploadFileActivity,
    "browser_download_file": BrowserDownloadFileActivity,
    "browser_screenshot": BrowserScreenshotActivity,
    "browser_hover": BrowserHoverActivity,
    "browser_scroll": BrowserScrollActivity,
    "browser_refresh": BrowserRefreshActivity,
    "browser_back": BrowserBackActivity,
    "browser_forward": BrowserForwardActivity,
    "browser_get_attribute": BrowserGetAttributeActivity,
    "browser_set_attribute": BrowserSetAttributeActivity,
    "browser_select_dropdown": BrowserSelectDropdownActivity,
    "browser_check_checkbox": BrowserCheckCheckboxActivity,
    "browser_uncheck_checkbox": BrowserUncheckCheckboxActivity,
    "browser_close": BrowserCloseActivity,

    # Database
    "db_connection": DbConnectionActivity,
    "db_query": DbQueryActivity,
    "db_execute": DbExecuteActivity,
    "db_insert_rows": DbInsertRowsActivity,
    "db_update_rows": DbUpdateRowsActivity,
    "db_delete_rows": DbDeleteRowsActivity,

    # Variable activities
    "declared_variable": DeclaredVariableActivity,
    "get_variable": GetVariableActivity,
    "set_variable": SetVariableActivity,
    "increment_variable": IncrementVariableActivity,
    "decrement_variable": DecrementVariableActivity,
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


from app.activities.control_flow import CONTROL_FLOW_ACTIVITIES


def is_control_flow(activity_key: str) -> bool:
    """Return whether *activity_key* is a recognized workflow control-flow node."""
    return activity_key in CONTROL_FLOW_ACTIVITIES


def get_control_flow_activity(activity_key: str) -> BaseActivity:
    """Instantiate the control-flow activity class for *activity_key*."""
    activity_cls = CONTROL_FLOW_ACTIVITIES.get(activity_key)
    if activity_cls is None:
        raise KeyError(f"No control-flow activity for '{activity_key}'")
    return activity_cls()

