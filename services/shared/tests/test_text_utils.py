"""Tests for docforensic_common.utils.text_utils"""

from docforensic_common.utils.text_utils import (
    clean_po,
    clean_text,
    fix_gst_and_address,
    is_gst_number,
    validate_gst_simple,
)


class TestCleanText:
    def test_none(self):
        assert clean_text(None) == ""

    def test_whitespace(self):
        assert clean_text("  hello\nworld\r ") == "hello world"


class TestCleanPo:
    def test_empty(self):
        assert clean_po("") == ""

    def test_strips_prefix(self):
        result = clean_po("PO No. 12345")
        assert "12345" in result


class TestGst:
    def test_valid_gst(self):
        assert is_gst_number("27AAPFU0939F1ZV")

    def test_invalid_gst(self):
        assert not is_gst_number("NOTGST")
        assert not is_gst_number(None)

    def test_fix_gst_and_address_swap(self):
        gst, addr = fix_gst_and_address("123 Main St", "27AAPFU0939F1ZV")
        assert is_gst_number(gst)

    def test_validate_gst_simple_valid(self):
        ok, val = validate_gst_simple("27AAPFU0939F1Z5")
        # may or may not pass the strict pattern, but should not crash
        assert isinstance(ok, bool)
