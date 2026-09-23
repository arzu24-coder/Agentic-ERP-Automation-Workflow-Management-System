"""Unit tests for multipart/form-data multi-file uploads (image + PDF, multiple images) in HttpApiRequestActivity."""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.activities.http_request import HttpApiRequestActivity, RESERVED_HTTP_KEYS


class TestHttpMultipartUpload(unittest.TestCase):
    """Test suite for multipart/form-data upload with multiple files, image + PDF, and multiple images."""

    def setUp(self):
        self.activity = HttpApiRequestActivity()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.td_path = Path(self.temp_dir.name)

        # Create dummy image and PDF files
        self.sample_jpg = self.td_path / "sample.jpg"
        self.sample_jpg.write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00" + b"image_data")

        self.sample_png = self.td_path / "sample.png"
        self.sample_png.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"png_data")

        self.sample_pdf = self.td_path / "sample.pdf"
        self.sample_pdf.write_bytes(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_mime_type_resolution(self):
        """Test MIME type resolution accurately identifies images, PDFs, and ignores 'file' type."""
        # PDF
        pdf_mime = HttpApiRequestActivity._resolve_mime_type("document.pdf", b"%PDF-1.4 dummy")
        self.assertEqual(pdf_mime, "application/pdf")

        # JPEG
        jpg_mime = HttpApiRequestActivity._resolve_mime_type("photo.jpg", b"\xff\xd8\xff dummy")
        self.assertEqual(jpg_mime, "image/jpeg")

        # PNG
        png_mime = HttpApiRequestActivity._resolve_mime_type("icon.png", b"\x89PNG\r\n\x1a\n dummy")
        self.assertEqual(png_mime, "image/png")

        # Invalid custom_mime="file" must be ignored and inferred from filename/content
        overridden = HttpApiRequestActivity._resolve_mime_type("invoice.pdf", b"%PDF-1.4", custom_mime="file")
        self.assertEqual(overridden, "application/pdf")

        overridden_img = HttpApiRequestActivity._resolve_mime_type("banner.jpg", b"\xff\xd8\xff", custom_mime="multifile")
        self.assertEqual(overridden_img, "image/jpeg")

        # Valid custom MIME is preserved
        custom = HttpApiRequestActivity._resolve_mime_type("file.bin", b"data", custom_mime="application/x-custom")
        self.assertEqual(custom, "application/x-custom")

    def test_extract_mixed_image_and_pdf_top_level(self):
        """Test extracting image and PDF passed as top-level payload keys."""
        payload = {
            "url": "https://httpbin.org/post",
            "method": "POST",
            "body_type": "FORM_DATA",
            "image": str(self.sample_jpg),
            "pdf": str(self.sample_pdf),
            "user_id": "usr_123",
        }

        form_data, file_specs, err = HttpApiRequestActivity._extract_form_data_and_files(
            raw_body=None,
            raw_files=None,
            single_file=None,
            payload=payload,
        )

        self.assertIsNone(err)
        self.assertEqual(form_data, {"user_id": "usr_123"})
        self.assertEqual(len(file_specs), 2)

        field_names = [fs[0] for fs in file_specs]
        file_paths = [fs[1] for fs in file_specs]

        self.assertIn("image", field_names)
        self.assertIn("pdf", field_names)
        self.assertIn(str(self.sample_jpg), file_paths)
        self.assertIn(str(self.sample_pdf), file_paths)

    def test_extract_two_images_top_level(self):
        """Test extracting two images passed as separate fields."""
        payload = {
            "url": "https://httpbin.org/post",
            "method": "POST",
            "body_type": "FORM_DATA",
            "image1": str(self.sample_jpg),
            "image2": str(self.sample_png),
        }

        form_data, file_specs, err = HttpApiRequestActivity._extract_form_data_and_files(
            raw_body=None,
            raw_files=None,
            single_file=None,
            payload=payload,
        )

        self.assertIsNone(err)
        self.assertEqual(len(file_specs), 2)
        field_names = {fs[0] for fs in file_specs}
        self.assertEqual(field_names, {"image1", "image2"})

    def test_extract_files_from_dict_body(self):
        """Test extracting files from a dictionary body (e.g. Postman JSON-style form data)."""
        raw_body = {
            "image": str(self.sample_jpg),
            "document": str(self.sample_pdf),
            "description": "Invoice and receipt",
        }

        form_data, file_specs, err = HttpApiRequestActivity._extract_form_data_and_files(
            raw_body=raw_body,
            raw_files=None,
            single_file=None,
        )

        self.assertIsNone(err)
        self.assertEqual(form_data, {"description": "Invoice and receipt"})
        self.assertEqual(len(file_specs), 2)
        field_map = {fs[0]: fs[1] for fs in file_specs}
        self.assertEqual(field_map["image"], str(self.sample_jpg))
        self.assertEqual(field_map["document"], str(self.sample_pdf))

    def test_extract_comma_separated_files(self):
        """Test comma-separated file string in raw_files is split into multiple files."""
        raw_files = f"{self.sample_jpg}, {self.sample_pdf}"

        form_data, file_specs, err = HttpApiRequestActivity._extract_form_data_and_files(
            raw_body=None,
            raw_files=raw_files,
            single_file=None,
            file_field_name="files",
        )

        self.assertIsNone(err)
        self.assertEqual(len(file_specs), 2)
        self.assertEqual(file_specs[0], ("files", str(self.sample_jpg)))
        self.assertEqual(file_specs[1], ("files", str(self.sample_pdf)))

    def test_extract_list_body_with_untyped_and_typed_rows(self):
        """Test Postman-style body array with key-value pairs."""
        raw_body = [
            {"key": "photo", "value": str(self.sample_jpg)},  # Untyped row with jpg path
            {"key": "pdf_doc", "value": str(self.sample_pdf), "type": "file"},  # Typed file row
            {"key": "title", "value": "KYC Documents", "type": "text"},
        ]

        form_data, file_specs, err = HttpApiRequestActivity._extract_form_data_and_files(
            raw_body=raw_body,
            raw_files=None,
            single_file=None,
        )

        self.assertIsNone(err)
        self.assertEqual(form_data, {"title": "KYC Documents"})
        self.assertEqual(len(file_specs), 2)
        field_map = {fs[0]: fs[1] for fs in file_specs}
        self.assertEqual(field_map["photo"], str(self.sample_jpg))
        self.assertEqual(field_map["pdf_doc"], str(self.sample_pdf))

    def test_prepare_files_bytes_and_mimes(self):
        """Test _prepare_files correctly reads bytes and generates accurate MIME types for image and PDF."""
        import contextlib

        file_specs = [
            ("image", str(self.sample_jpg)),
            ("pdf", str(self.sample_pdf)),
        ]

        with contextlib.ExitStack() as stack:
            prepared, err = asyncio.run(self.activity._prepare_files(file_specs, stack))

        self.assertIsNone(err)
        self.assertIsNotNone(prepared)
        self.assertEqual(len(prepared), 2)

        # Check image item
        img_field, (img_name, img_bytes, img_mime) = prepared[0]
        self.assertEqual(img_field, "image")
        self.assertEqual(img_name, "sample.jpg")
        self.assertEqual(img_mime, "image/jpeg")
        self.assertTrue(isinstance(img_bytes, bytes))
        self.assertTrue(len(img_bytes) > 0)

        # Check PDF item
        pdf_field, (pdf_name, pdf_bytes, pdf_mime) = prepared[1]
        self.assertEqual(pdf_field, "pdf")
        self.assertEqual(pdf_name, "sample.pdf")
        self.assertEqual(pdf_mime, "application/pdf")
        self.assertTrue(isinstance(pdf_bytes, bytes))
        self.assertTrue(len(pdf_bytes) > 0)

    def test_run_http_request_with_image_and_pdf(self):
        """End-to-end run test mocking httpx client to inspect multipart request kwargs."""
        input_data = {
            "url": "https://api.example.com/v1/upload",
            "method": "POST",
            "body_type": "FORM_DATA",
            "image": str(self.sample_jpg),
            "pdf": str(self.sample_pdf),
            "notes": "Medical records and ID photo",
        }

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.is_success = True
        mock_resp.headers = {"content-type": "application/json"}
        mock_resp.json.return_value = {"uploaded": 2, "status": "ok"}
        mock_resp.content = b'{"uploaded": 2, "status": "ok"}'
        mock_resp.url = "https://api.example.com/v1/upload"

        captured_kwargs = {}

        async def fake_request(*args, **kwargs):
            captured_kwargs.update(kwargs)
            return mock_resp

        with patch("httpx.AsyncClient.request", side_effect=fake_request):
            res = asyncio.run(self.activity.run(input_data=input_data, config={}, context={}))

        self.assertTrue(res["success"])
        self.assertEqual(res["status_code"], 200)

        # Verify multipart payload
        self.assertIn("files", captured_kwargs)
        self.assertIn("data", captured_kwargs)
        self.assertEqual(captured_kwargs["data"], {"notes": "Medical records and ID photo"})

        sent_files = captured_kwargs["files"]
        self.assertEqual(len(sent_files), 2)

        file1 = sent_files[0]
        file2 = sent_files[1]

        self.assertEqual(file1[0], "image")
        self.assertEqual(file1[1][0], "sample.jpg")
        self.assertEqual(file1[1][2], "image/jpeg")

        self.assertEqual(file2[0], "pdf")
        self.assertEqual(file2[1][0], "sample.pdf")
        self.assertEqual(file2[1][2], "application/pdf")

    def test_run_http_request_with_two_images_in_files_list(self):
        """Test uploading two images under a shared 'files' list."""
        input_data = {
            "url": "https://api.example.com/v1/upload-photos",
            "method": "POST",
            "body_type": "FORM_DATA",
            "files": [str(self.sample_jpg), str(self.sample_png)],
            "file_field_name": "photos",
        }

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.is_success = True
        mock_resp.headers = {"content-type": "application/json"}
        mock_resp.json.return_value = {"count": 2}
        mock_resp.content = b'{"count": 2}'
        mock_resp.url = "https://api.example.com/v1/upload-photos"

        captured_kwargs = {}

        async def fake_request(*args, **kwargs):
            captured_kwargs.update(kwargs)
            return mock_resp

        with patch("httpx.AsyncClient.request", side_effect=fake_request):
            res = asyncio.run(self.activity.run(input_data=input_data, config={}, context={}))

        self.assertTrue(res["success"])
        sent_files = captured_kwargs["files"]
        self.assertEqual(len(sent_files), 2)
        self.assertEqual(sent_files[0][0], "photos")
        self.assertEqual(sent_files[0][1][2], "image/jpeg")
        self.assertEqual(sent_files[1][0], "photos")
        self.assertEqual(sent_files[1][1][2], "image/png")

    def test_auto_detect_form_data_when_image_and_pdf_present(self):
        """Test body_type is automatically inferred as FORM_DATA when files are passed without explicit body_type."""
        input_data = {
            "url": "https://api.example.com/v1/auto-detect",
            "method": "POST",
            "image": str(self.sample_jpg),
            "pdf": str(self.sample_pdf),
        }

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.is_success = True
        mock_resp.headers = {}
        mock_resp.content = b'{"ok": true}'
        mock_resp.url = "https://api.example.com/v1/auto-detect"

        captured_kwargs = {}

        async def fake_request(*args, **kwargs):
            captured_kwargs.update(kwargs)
            return mock_resp

        with patch("httpx.AsyncClient.request", side_effect=fake_request):
            res = asyncio.run(self.activity.run(input_data=input_data, config={}, context={}))

        self.assertTrue(res["success"])
        self.assertIn("files", captured_kwargs)
        self.assertEqual(len(captured_kwargs["files"]), 2)

    def test_list_of_file_dicts_with_custom_field_names(self):
        """Test files list containing dicts with explicit 'field' or 'field_name' keys."""
        payload = {
            "files": [
                {"path": str(self.sample_jpg), "field": "avatar"},
                {"path": str(self.sample_pdf), "field_name": "kyc_document"},
            ]
        }

        form_data, file_specs, err = HttpApiRequestActivity._extract_form_data_and_files(
            raw_body=None,
            raw_files=payload["files"],
            single_file=None,
        )

        self.assertIsNone(err)
        self.assertEqual(len(file_specs), 2)
        self.assertEqual(file_specs[0][0], "avatar")
        self.assertEqual(file_specs[1][0], "kyc_document")


if __name__ == "__main__":
    unittest.main()
