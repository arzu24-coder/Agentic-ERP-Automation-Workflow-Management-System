"""Unit tests for all 19 PDF activities in TDF_Agentic_Workflow."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pypdf import PdfReader

from app.activities.base import BaseActivity
from app.activities.pdf_activities.utils import sanitize_error_for_log
from app.services.registry import ACTIVITY_REGISTRY, get_activity, is_registered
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
from app.activities.pdf_activities.rotate_pdf import RotatePdfActivity
from app.activities.pdf_activities.search_pdf import SearchPdfActivity
from app.activities.pdf_activities.split_pdf import SplitPdfActivity
from app.activities.pdf_activities.stamp_pdf import StampPdfActivity
from app.activities.pdf_activities.unlock_pdf import UnlockPdfActivity
from app.activities.pdf_activities.watermark_pdf import WatermarkPdfActivity
from app.activities.pdf_activities.word_to_pdf import WordToPdfActivity


@pytest.fixture(scope="module")
def temp_dir():
    d = tempfile.mkdtemp(prefix="tdf_pdf_test_")
    yield Path(d)
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(scope="module")
def sample_pdf_1(temp_dir):
    """Create a sample 2-page PDF."""
    path = temp_dir / "sample1.pdf"
    act = CreatePdfActivity()
    import asyncio

    res = asyncio.run(
        act.run(
            {
                "title": "Doc Forensics Report 1",
                "content": "First page content with invoice details and account numbers.\n\nSecond section paragraph.",
                "output_filename": str(path),
            },
            {},
            {},
        )
    )
    assert res["success"] is True
    return path


@pytest.fixture(scope="module")
def sample_pdf_2(temp_dir):
    """Create a second sample PDF."""
    path = temp_dir / "sample2.pdf"
    act = CreatePdfActivity()
    import asyncio

    res = asyncio.run(
        act.run(
            {
                "title": "Doc Forensics Annex 2",
                "content": "Annex details and notes.\n\nApproval remarks here.",
                "output_filename": str(path),
            },
            {},
            {},
        )
    )
    assert res["success"] is True
    return path


@pytest.fixture(scope="module")
def sample_rsa_key():
    """Generate an RSA private key in PEM format."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return pem.decode("utf-8")


# ---------------------------------------------------------------------------
# 1. Registry tests
# ---------------------------------------------------------------------------
def test_all_19_pdf_activities_registered():
    expected_keys = [
        "merge_pdf",
        "split_pdf",
        "rotate_pdf",
        "delete_pages",
        "add_pages",
        "compress_pdf",
        "protect_pdf",
        "unlock_pdf",
        "convert_pdf",
        "pdf_to_word",
        "pdf_to_excel",
        "pdf_to_image",
        "word_to_pdf",
        "search_pdf",
        "get_pdf_metadata",
        "digital_signature",
        "watermark_pdf",
        "stamp_pdf",
        "create_pdf",
    ]
    for key in expected_keys:
        assert is_registered(key), f"Activity '{key}' is not registered in ACTIVITY_REGISTRY"
        instance = get_activity(key)
        assert isinstance(instance, BaseActivity)
        assert instance.activity_key == key


# ---------------------------------------------------------------------------
# 2. Activity: create_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_create_pdf(temp_dir):
    out = temp_dir / "test_created.pdf"
    act = CreatePdfActivity()
    res = await act.run(
        {
            "title": "Test Title",
            "content": "Paragraph 1\n\nParagraph 2",
            "output_filename": str(out),
        },
        {},
        {},
    )
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()
    assert res["data"]["status"] == "success"


@pytest.mark.asyncio
async def test_create_pdf_invalid_input():
    act = CreatePdfActivity()
    res = await act.run({}, {}, {})
    assert res["success"] is False
    assert "required" in res["error"]


# ---------------------------------------------------------------------------
# 3. Activity: merge_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_merge_pdf_two_valid(sample_pdf_1, sample_pdf_2, temp_dir):
    """Verify 1: Two valid PDFs merge successfully, 5: readable, 6: total_pages, 7: merged_count."""
    out = temp_dir / "merged_two_valid.pdf"
    act = MergePdfActivity()

    reader_1 = PdfReader(str(sample_pdf_1))
    reader_2 = PdfReader(str(sample_pdf_2))
    expected_pages = len(reader_1.pages) + len(reader_2.pages)

    res = await act.run(
        {
            "files": [str(sample_pdf_1), str(sample_pdf_2)],
            "output_filename": str(out),
        },
        {},
        {},
    )
    # Verification 1: Two valid PDFs merge successfully
    assert res["success"] is True
    assert res["data"]["status"] == "success"
    out_file = Path(res["data"]["file"])
    assert out_file.is_file()

    # Verification 5: Output PDF is readable
    merged_reader = PdfReader(str(out_file))
    assert len(merged_reader.pages) == expected_pages

    # Verification 6: total_pages is correct
    assert res["data"]["total_pages"] == expected_pages

    # Verification 7: merged_count is correct
    assert res["data"]["merged_count"] == 2


@pytest.mark.asyncio
async def test_merge_pdf_three_or_more_preserves_order(temp_dir):
    """Verify 2: Three or more PDFs preserve input order, 6: total_pages, 7: merged_count."""
    create_act = CreatePdfActivity()
    merge_act = MergePdfActivity()

    # Create 3 distinct PDFs with unique content
    pdf_a = temp_dir / "doc_alpha.pdf"
    pdf_b = temp_dir / "doc_beta.pdf"
    pdf_c = temp_dir / "doc_gamma.pdf"

    await create_act.run({"title": "ALPHA_TITLE", "content": "ALPHA_BODY_CONTENT", "output_filename": str(pdf_a)}, {}, {})
    await create_act.run({"title": "BETA_TITLE", "content": "BETA_BODY_CONTENT", "output_filename": str(pdf_b)}, {}, {})
    await create_act.run({"title": "GAMMA_TITLE", "content": "GAMMA_BODY_CONTENT", "output_filename": str(pdf_c)}, {}, {})

    merged_out = temp_dir / "merged_three_ordered.pdf"
    res = await merge_act.run(
        {
            "files": [str(pdf_a), str(pdf_b), str(pdf_c)],
            "output_filename": str(merged_out),
        },
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["merged_count"] == 3
    assert res["data"]["total_pages"] == 3

    # Verify order is strictly preserved
    reader = PdfReader(str(merged_out))
    assert len(reader.pages) == 3
    assert "ALPHA_TITLE" in reader.pages[0].extract_text()
    assert "BETA_TITLE" in reader.pages[1].extract_text()
    assert "GAMMA_TITLE" in reader.pages[2].extract_text()


@pytest.mark.asyncio
async def test_merge_pdf_missing_file_safe_error(sample_pdf_1):
    """Verify 3: Missing input file returns a safe error without leaking internal info."""
    act = MergePdfActivity()
    res = await act.run(
        {"files": [str(sample_pdf_1), "missing_document_xyz.pdf"]},
        {},
        {},
    )
    assert res["success"] is False
    assert res["error"] == "Input file not found: missing_document_xyz.pdf"
    # Ensure no stack traces or filesystem paths leaked
    assert "Traceback" not in res["error"]
    assert "/" not in res["error"]
    assert "\\" not in res["error"]


@pytest.mark.asyncio
async def test_merge_pdf_corrupt_file_safe_error(sample_pdf_1, temp_dir):
    """Verify 4: Invalid/corrupt PDF returns a safe error without raw exception or traceback."""
    corrupt_file = temp_dir / "corrupted_document.pdf"
    with open(corrupt_file, "wb") as f:
        f.write(b"%PDF-1.4\nNOT_A_VALID_PDF_STREAM_OR_HEADER_CORRUPTED_BYTES_HERE\n%%EOF")

    act = MergePdfActivity()
    res = await act.run(
        {"files": [str(sample_pdf_1), str(corrupt_file)], "output_filename": str(temp_dir / "out_corrupt.pdf")},
        {},
        {},
    )
    assert res["success"] is False
    assert res["error"] == "Failed to read or append PDF 'corrupted_document.pdf'."
    # Ensure internal exception details or stack traces are not leaked
    assert "PdfReadError" not in res["error"]
    assert "Traceback" not in res["error"]
    assert "Exception" not in res["error"]


@pytest.mark.asyncio
async def test_merge_pdf_validation(sample_pdf_1):
    act = MergePdfActivity()
    # Missing files
    res = await act.run({}, {}, {})
    assert res["success"] is False

    # Single file
    res = await act.run({"files": [str(sample_pdf_1)]}, {}, {})
    assert res["success"] is False
    assert "At least two" in res["error"]


def test_sanitize_error_for_log_redacts_credentials():
    """Verify that sensitive credentials, passwords, and tokens are masked before logging."""
    # Embedded URL password
    err1 = "Connection failed: https://app_user:SuperSecretPass99@internal.host/files/test.pdf"
    clean1 = sanitize_error_for_log(err1)
    assert "SuperSecretPass99" not in clean1
    assert "https://app_user:***@internal.host" in clean1

    # Key-value password
    err2 = "PdfReadError: password='CleartextSecretPassword' is not valid"
    clean2 = sanitize_error_for_log(err2)
    assert "CleartextSecretPassword" not in clean2
    assert "password='***'" in clean2

    # Secret or auth token
    err3 = "Auth error: api_key='sk-1234567890abcdef' token: secret_jwt_token_here"
    clean3 = sanitize_error_for_log(err3)
    assert "sk-1234567890abcdef" not in clean3
    assert "secret_jwt_token_here" not in clean3

    # Normal error should not be changed unnecessarily
    normal_err = "EOF marker not found at stream index 452"
    clean_normal = sanitize_error_for_log(normal_err)
    assert clean_normal == normal_err


# ---------------------------------------------------------------------------
# 4. Activity: split_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_split_pdf_all_pages(sample_pdf_1, sample_pdf_2, temp_dir):
    """Verify all pages split correctly, output in downloads dir, and repeated runs have unique files."""
    merge_act = MergePdfActivity()
    multi_doc = temp_dir / "multi_page_to_split.pdf"
    await merge_act.run(
        {"files": [str(sample_pdf_1), str(sample_pdf_2)], "output_filename": str(multi_doc)},
        {},
        {},
    )

    act = SplitPdfActivity()
    res1 = await act.run({"file": str(multi_doc)}, {}, {})
    assert res1["success"] is True
    assert res1["data"]["status"] == "success"
    files1 = res1["data"]["files"]
    assert res1["data"]["count"] == len(files1)
    assert len(files1) >= 2

    # Check each file is a valid 1-page PDF
    for f in files1:
        f_path = Path(f)
        assert f_path.is_file()
        reader = PdfReader(str(f_path))
        assert len(reader.pages) == 1

    # Repeated execution should produce unique filenames, not silently overwrite
    res2 = await act.run({"file": str(sample_pdf_1)}, {}, {})
    assert res2["success"] is True
    files2 = res2["data"]["files"]
    assert files1 != files2
    for f in files2:
        assert Path(f).is_file()


@pytest.mark.asyncio
async def test_split_pdf_selected_pages(sample_pdf_1):
    """Verify selected pages (1-indexed) split correctly."""
    act = SplitPdfActivity()
    res = await act.run(
        {"file": str(sample_pdf_1), "pages": [1]},
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["count"] == 1
    assert len(res["data"]["files"]) == 1
    single_file = Path(res["data"]["files"][0])
    assert single_file.is_file()
    reader = PdfReader(str(single_file))
    assert len(reader.pages) == 1


@pytest.mark.asyncio
async def test_split_pdf_invalid_pages(sample_pdf_1):
    """Verify invalid page numbers return validation errors."""
    act = SplitPdfActivity()
    res = await act.run(
        {"file": str(sample_pdf_1), "pages": [999]},
        {},
        {},
    )
    assert res["success"] is False
    assert "out of range" in res["error"].lower()


@pytest.mark.asyncio
async def test_split_pdf_nonexistent_file_safe_error():
    """Verify missing file returns a safe, filename-only error without exposing full path."""
    act = SplitPdfActivity()
    res = await act.run({"file": "/deep/internal/sensitive/path/missing_doc.pdf"}, {}, {})
    assert res["success"] is False
    assert res["error"] == "Input file not found: missing_doc.pdf"
    assert "/deep/internal" not in res["error"]
    assert "Traceback" not in res["error"]


@pytest.mark.asyncio
async def test_split_pdf_corrupt_file_safe_error(temp_dir):
    """Verify corrupt/invalid PDF returns a safe generic error without leaking internals."""
    corrupt_file = temp_dir / "corrupted_split.pdf"
    with open(corrupt_file, "wb") as f:
        f.write(b"%PDF-1.4\nNOT_A_VALID_PDF_STREAM_SPLIT_TEST\n%%EOF")

    act = SplitPdfActivity()
    res = await act.run({"file": str(corrupt_file)}, {}, {})
    assert res["success"] is False
    assert res["error"] == "Failed to split the provided PDF."
    assert "Traceback" not in res["error"]
    assert "PdfReadError" not in res["error"]


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 5. Activity: rotate_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_rotate_pdf_all_pages(sample_pdf_1, temp_dir):
    """Verify all pages rotate by 90 degrees and contract matches."""
    act = RotatePdfActivity()
    res = await act.run(
        {
            "file": str(sample_pdf_1),
            "angle": 90,
            "pages": "all",
        },
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["status"] == "success"
    assert res["data"]["angle"] == 90
    assert res["data"]["total_pages"] >= 1
    assert res["data"]["rotated_pages"] == list(range(1, res["data"]["total_pages"] + 1))

    out_path = Path(res["data"]["file"])
    assert out_path.is_file()
    reader = PdfReader(str(out_path))
    for page in reader.pages:
        assert page.get("/Rotate", 0) == 90


@pytest.mark.asyncio
async def test_rotate_pdf_selected_pages(sample_pdf_1, sample_pdf_2, temp_dir):
    """Verify only selected pages are rotated and unselected remain unchanged."""
    # Create 2-page PDF
    merge_act = MergePdfActivity()
    two_page = temp_dir / "two_page_for_rotate.pdf"
    await merge_act.run(
        {"files": [str(sample_pdf_1), str(sample_pdf_2)], "output_filename": str(two_page)},
        {},
        {},
    )

    act = RotatePdfActivity()
    res = await act.run(
        {
            "file_path": str(two_page),
            "angle": 180,
            "pages": [2],
        },
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["status"] == "success"
    assert res["data"]["total_pages"] == 2
    assert res["data"]["rotated_pages"] == [2]
    assert res["data"]["angle"] == 180

    reader = PdfReader(res["data"]["file"])
    assert len(reader.pages) == 2
    assert reader.pages[0].get("/Rotate", 0) == 0
    assert reader.pages[1].get("/Rotate", 0) == 180


@pytest.mark.asyncio
async def test_rotate_pdf_invalid_angles(sample_pdf_1):
    """Verify 0, negative, 45, 360, booleans, and non-ints are rejected."""
    act = RotatePdfActivity()
    invalid_angles = [0, -90, 45, 360, True, False, "invalid", None]
    for angle in invalid_angles:
        res = await act.run(
            {"file": str(sample_pdf_1), "angle": angle},
            {},
            {},
        )
        assert res["success"] is False, f"Angle {angle!r} should have been rejected"
        assert "Rotation angle must be one of: 90, 180, 270." in res["error"]


@pytest.mark.asyncio
async def test_rotate_pdf_missing_file_safe_error():
    """Verify non-existent file returns safe filename-only error."""
    act = RotatePdfActivity()
    res = await act.run(
        {"file": "/sensitive/root/path/to/missing_rotate_doc.pdf", "angle": 90},
        {},
        {},
    )
    assert res["success"] is False
    assert res["error"] == "Input file not found: missing_rotate_doc.pdf"
    assert "/sensitive/root" not in res["error"]


@pytest.mark.asyncio
async def test_rotate_pdf_corrupt_file_safe_error(temp_dir):
    """Verify corrupted PDF returns safe generic error."""
    corrupt_file = temp_dir / "corrupted_rotate.pdf"
    with open(corrupt_file, "wb") as f:
        f.write(b"%PDF-1.4\nCORRUPT_BYTES_FOR_ROTATE_TEST\n%%EOF")

    act = RotatePdfActivity()
    res = await act.run(
        {"file": str(corrupt_file), "angle": 90},
        {},
        {},
    )
    assert res["success"] is False
    assert res["error"] == "Failed to rotate the provided PDF."
    assert "Traceback" not in res["error"]


@pytest.mark.asyncio
async def test_rotate_pdf_pages_1_and_3_and_invalid_page(temp_dir):
    """Verify pages: [1, 3] on a 3-page PDF and pages: [999] validation error."""
    create_act = CreatePdfActivity()
    p1 = temp_dir / "p1.pdf"
    p2 = temp_dir / "p2.pdf"
    p3 = temp_dir / "p3.pdf"
    three_page = temp_dir / "three_page_rotate.pdf"
    await create_act.run({"title": "Page 1", "content": "P1", "output_filename": str(p1)}, {}, {})
    await create_act.run({"title": "Page 2", "content": "P2", "output_filename": str(p2)}, {}, {})
    await create_act.run({"title": "Page 3", "content": "P3", "output_filename": str(p3)}, {}, {})
    merge_act = MergePdfActivity()
    await merge_act.run({"files": [str(p1), str(p2), str(p3)], "output_filename": str(three_page)}, {}, {})

    act = RotatePdfActivity()

    # Case 2: Rotate selected pages [1, 3] by 180 degrees
    res = await act.run(
        {"file": str(three_page), "pages": [1, 3], "angle": 180},
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["rotated_pages"] == [1, 3]
    assert res["data"]["total_pages"] == 3
    assert res["data"]["angle"] == 180
    reader = PdfReader(res["data"]["file"])
    assert reader.pages[0].get("/Rotate", 0) == 180
    assert reader.pages[1].get("/Rotate", 0) == 0
    assert reader.pages[2].get("/Rotate", 0) == 180

    # Case 4: Invalid page [999]
    res_inv = await act.run(
        {"file": str(three_page), "pages": [999], "angle": 90},
        {},
        {},
    )
    assert res_inv["success"] is False
    assert "out of range" in res_inv["error"].lower()


@pytest.mark.asyncio
async def test_rotate_pdf_duplicate_execution_non_overwrite(sample_pdf_1, temp_dir):
    """Case 5: Run activity twice with same output_filename and verify second does not overwrite."""
    act = RotatePdfActivity()
    target_name = "test_rotated_dedup.pdf"

    # Execution 1
    res1 = await act.run(
        {"file": str(sample_pdf_1), "pages": "all", "angle": 90, "output_filename": target_name},
        {},
        {},
    )
    assert res1["success"] is True
    file1 = Path(res1["data"]["file"])
    assert file1.is_file()

    # Write marker or check modification
    file1_bytes = file1.read_bytes()

    # Execution 2 with the EXACT same output_filename
    res2 = await act.run(
        {"file": str(sample_pdf_1), "pages": "all", "angle": 90, "output_filename": target_name},
        {},
        {},
    )
    assert res2["success"] is True
    file2 = Path(res2["data"]["file"])
    assert file2.is_file()

    # Verify file 1 was NOT overwritten and file 2 is a separate file
    assert str(file1) != str(file2)
    assert file1.exists()
    assert file1.read_bytes() == file1_bytes


@pytest.mark.asyncio
async def test_rotate_pdf_output_filename_without_extension(sample_pdf_1):
    """Verify output_filename without .pdf extension gets .pdf added."""
    act = RotatePdfActivity()
    res = await act.run(
        {"file": str(sample_pdf_1), "angle": 90, "output_filename": "rotated_without_extension"},
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["file"].endswith(".pdf")
    assert Path(res["data"]["file"]).is_file()


# ---------------------------------------------------------------------------
# 6. Activity: delete_pages
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_delete_pages(sample_pdf_1, sample_pdf_2, temp_dir):
    # First create a 3-page PDF to delete from
    merge_act = MergePdfActivity()
    three_page = temp_dir / "three_page.pdf"
    await merge_act.run(
        {"files": [str(sample_pdf_1), str(sample_pdf_2)], "output_filename": str(three_page)},
        {},
        {},
    )

    act = DeletePagesActivity()
    out = temp_dir / "deleted_page.pdf"
    res = await act.run(
        {"file": str(three_page), "pages": [1], "output_filename": str(out)},
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["status"] == "success"
    assert Path(res["data"]["file"]).is_file()
    assert 1 in res["data"]["deleted_pages"]


@pytest.mark.asyncio
async def test_delete_pages_all_pages_fails(sample_pdf_1):
    act = DeletePagesActivity()
    # Try deleting all pages
    res = await act.run({"file": str(sample_pdf_1), "pages": [1, 2, 3, 4, 5]}, {}, {})
    assert res["success"] is False
    assert "range" in res["error"] or "all pages" in res["error"]


# ---------------------------------------------------------------------------
# 7. Activity: add_pages
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_add_pages(sample_pdf_1, sample_pdf_2, temp_dir):
    out = temp_dir / "added_pages.pdf"
    act = AddPagesActivity()
    res = await act.run(
        {
            "file": str(sample_pdf_1),
            "source_file": str(sample_pdf_2),
            "position": "end",
            "output_filename": str(out),
        },
        {},
        {},
    )
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()
    assert res["data"]["status"] == "success"


# ---------------------------------------------------------------------------
# 8. Activity: compress_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_compress_pdf(sample_pdf_1, temp_dir):
    out = temp_dir / "compressed.pdf"
    act = CompressPdfActivity()
    res = await act.run(
        {"file": str(sample_pdf_1), "compression": "medium", "output_filename": str(out)},
        {},
        {},
    )
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()
    assert res["data"]["status"] == "success"


# ---------------------------------------------------------------------------
# 9. Activity: protect_pdf and unlock_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_protect_and_unlock_pdf(sample_pdf_1, temp_dir):
    prot_out = temp_dir / "protected.pdf"
    protect_act = ProtectPdfActivity()
    res_prot = await protect_act.run(
        {
            "file": str(sample_pdf_1),
            "password": "SecretPassword123!",
            "output_filename": str(prot_out),
        },
        {},
        {},
    )
    assert res_prot["success"] is True
    assert Path(res_prot["data"]["file"]).is_file()

    # Test wrong password fails
    unlock_act = UnlockPdfActivity()
    res_wrong = await unlock_act.run(
        {"file": str(prot_out), "password": "WrongPassword"},
        {},
        {},
    )
    assert res_wrong["success"] is False
    assert "Incorrect password" in res_wrong["error"]

    # Test correct password unlocks
    unlocked_out = temp_dir / "unlocked.pdf"
    res_unlock = await unlock_act.run(
        {
            "file": str(prot_out),
            "password": "SecretPassword123!",
            "output_filename": str(unlocked_out),
        },
        {},
        {},
    )
    assert res_unlock["success"] is True
    assert Path(res_unlock["data"]["file"]).is_file()
    assert res_unlock["data"]["is_encrypted"] is False


# ---------------------------------------------------------------------------
# 10. Activity: search_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_search_pdf(sample_pdf_1):
    act = SearchPdfActivity()
    # Positive search
    res = await act.run({"file": str(sample_pdf_1), "query": "invoice"}, {}, {})
    assert res["success"] is True
    assert res["data"]["found"] is True
    assert len(res["data"]["matches"]) > 0

    # Negative search
    res_neg = await act.run({"file": str(sample_pdf_1), "query": "nonexistenttermxyz999"}, {}, {})
    assert res_neg["success"] is True
    assert res_neg["data"]["found"] is False
    assert len(res_neg["data"]["matches"]) == 0


# ---------------------------------------------------------------------------
# 11. Activity: get_pdf_metadata
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_get_pdf_metadata(sample_pdf_1):
    act = GetPdfMetadataActivity()
    res = await act.run({"file": str(sample_pdf_1)}, {}, {})
    assert res["success"] is True
    assert res["data"]["status"] == "success"
    assert "pages" in res["data"]["metadata"]
    assert res["data"]["metadata"]["pages"] >= 1


# ---------------------------------------------------------------------------
# 12. Activity: watermark_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_watermark_pdf(sample_pdf_1, temp_dir):
    out = temp_dir / "watermarked.pdf"
    act = WatermarkPdfActivity()
    res = await act.run(
        {
            "file": str(sample_pdf_1),
            "text": "CONFIDENTIAL",
            "opacity": 0.4,
            "rotation": 45,
            "output_filename": str(out),
        },
        {},
        {},
    )
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()
    assert res["data"]["watermarked_pages_count"] >= 1


# ---------------------------------------------------------------------------
# 13. Activity: stamp_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_stamp_pdf(sample_pdf_1, temp_dir):
    out = temp_dir / "stamped.pdf"
    act = StampPdfActivity()
    res = await act.run(
        {
            "file": str(sample_pdf_1),
            "text": "APPROVED",
            "page": 1,
            "position": "top-right",
            "color": "red",
            "output_filename": str(out),
        },
        {},
        {},
    )
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()
    assert res["data"]["stamped_page"] == 1


# ---------------------------------------------------------------------------
# 14. Activity: pdf_to_word
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_pdf_to_word(sample_pdf_1, temp_dir):
    out = temp_dir / "converted.docx"
    act = PdfToWordActivity()
    res = await act.run(
        {"file": str(sample_pdf_1), "output_filename": str(out)},
        {},
        {},
    )
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()
    assert res["data"]["pages_converted"] >= 1


# ---------------------------------------------------------------------------
# 15. Activity: word_to_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_word_to_pdf(sample_pdf_1, temp_dir):
    # First convert sample PDF to docx
    docx_path = temp_dir / "intermediate.docx"
    p2w = PdfToWordActivity()
    await p2w.run({"file": str(sample_pdf_1), "output_filename": str(docx_path)}, {}, {})

    # Then convert docx back to PDF
    pdf_out = temp_dir / "back_to_pdf.pdf"
    w2p = WordToPdfActivity()
    res = await w2p.run({"file": str(docx_path), "output_filename": str(pdf_out)}, {}, {})
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()


# ---------------------------------------------------------------------------
# 16. Activity: pdf_to_excel
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_pdf_to_excel(sample_pdf_1, temp_dir):
    out = temp_dir / "extracted_table.xlsx"
    act = PdfToExcelActivity()
    res = await act.run(
        {"file": str(sample_pdf_1), "output_filename": str(out)},
        {},
        {},
    )
    assert res["success"] is True
    assert Path(res["data"]["file"]).is_file()
    assert res["data"]["sheets_created"] >= 1


# ---------------------------------------------------------------------------
# 17. Activity: pdf_to_image
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_pdf_to_image(sample_pdf_1):
    act = PdfToImageActivity()
    res = await act.run(
        {"file": str(sample_pdf_1), "format": "png", "dpi": 100},
        {},
        {},
    )
    assert res["success"] is True
    assert len(res["data"]["files"]) >= 1
    for img in res["data"]["files"]:
        assert Path(img).is_file()


# ---------------------------------------------------------------------------
# 18. Activity: convert_pdf
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_convert_pdf(sample_pdf_1, temp_dir):
    act = ConvertPdfActivity()

    # Convert to docx
    res_docx = await act.run({"file": str(sample_pdf_1), "target_format": "docx"}, {}, {})
    assert res_docx["success"] is True
    assert Path(res_docx["data"]["file"]).is_file()

    # Convert to txt
    res_txt = await act.run({"file": str(sample_pdf_1), "target_format": "txt"}, {}, {})
    assert res_txt["success"] is True
    assert Path(res_txt["data"]["file"]).is_file()


# ---------------------------------------------------------------------------
# 19. Activity: digital_signature
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_digital_signature(sample_pdf_1, sample_rsa_key, temp_dir):
    sig_out = temp_dir / "doc.sig"
    act = DigitalSignatureActivity()
    res = await act.run(
        {
            "file": str(sample_pdf_1),
            "private_key": sample_rsa_key,
            "output_filename": str(sig_out),
        },
        {},
        {},
    )
    assert res["success"] is True
    assert res["data"]["status"] == "success"
    assert "signature" in res["data"]
    assert res["data"]["algorithm"] == "SHA256withRSA"
    assert Path(res["data"]["signature_file"]).is_file()
