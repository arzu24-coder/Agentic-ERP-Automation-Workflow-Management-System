"""Text-cleaning and GST-validation helpers.

Copied as-is from old_mono_app/utils/text_utils.py — used by
document-service and custom-client-service for OCR post-processing.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# PO number cleaning
# ---------------------------------------------------------------------------


def clean_po(po: str, prefix: str = "O.25-26.") -> str:
    """Clean and normalise a purchase-order string."""
    if not po:
        return ""

    po = po.replace("\u2018", "").replace("\u2019", "").replace("'", "").strip()
    po = re.sub(r"^(P\.?\s*No\.?|PO\s*No\.?|NO\.?|:)", "", po, flags=re.IGNORECASE).strip()
    po = po.replace("0.25-26.", "O.25-26.")
    match = re.search(r"(\d+)$", po)
    return f"{prefix}{match.group(1)}" if match else po


# ---------------------------------------------------------------------------
# Generic text helpers
# ---------------------------------------------------------------------------


def clean_text(value: str | None) -> str:
    """Collapse whitespace and strip."""
    if value is None:
        return ""
    return str(value).replace("\n", " ").replace("\r", " ").strip()


# ---------------------------------------------------------------------------
# GST validation & OCR correction
# ---------------------------------------------------------------------------

GST_PATTERN = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9]Z[0-9A-Z]$"

OCR_FIX: dict[str, str] = {
    "4": "A",
    "8": "B",
    "3": "B",
    "0": "O",
    "6": "G",
    "1": "I",
    "5": "S",
    "2": "Z",
    "7": "Z",
}


def is_gst_number(value: str | None) -> bool:
    """Return ``True`` if *value* looks like an Indian GST number."""
    return bool(re.match(r"^[0-9]{2}[A-Z0-9]{10}[0-9A-Z]{3}$", value or ""))


def fix_gst_and_address(gst: str, address: str) -> tuple[str, str]:
    """Swap *gst* and *address* if they appear to be transposed."""
    gst = clean_text(gst)
    address = clean_text(address)
    if gst and not is_gst_number(gst) and is_gst_number(address):
        return address, gst
    if address and is_gst_number(address) and not is_gst_number(gst):
        return address, gst
    return gst, address


def fix_ocr_gst(gst: str) -> str:
    """Attempt common OCR digit→letter corrections on a GST string."""
    gst = gst.strip().upper()
    chars = list(gst)
    for i, ch in enumerate(chars):
        if 2 <= i <= 6 or i == 11 or i == 13:
            if ch.isdigit():
                chars[i] = OCR_FIX.get(ch, ch)
    return "".join(chars)


def validate_gst_simple(gst: str) -> tuple[bool, str]:
    """Validate and optionally auto-correct a GST number."""
    if re.match(GST_PATTERN, gst):
        return True, gst
    corrected = fix_ocr_gst(gst)
    if re.match(GST_PATTERN, corrected):
        return True, corrected
    return False, gst
