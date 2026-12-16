"""Unit tests for SAP Sales Order workflow fetching Excel attachment directly from AWS S3."""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.activities.attachment_selector import AttachmentSelectorActivity
from app.activities.http_request import HttpApiRequestActivity
from app.activities.s3 import S3DownloadActivity
from app.services.template import resolve_path, resolve_template


class TestSapS3ExcelWorkflow(unittest.TestCase):
    """Test suite for S3 Excel attachment retrieval and Excel extraction API integration."""

    def setUp(self):
        self.sample_context = {
            "node_email_recv": {
                "success": True,
                "data": {
                    "count": 1,
                    "messages": [
                        {
                            "message_id": "msg_123",
                            "subject": "SAP Sales Order Request",
                            "from": "customer@example.com",
                            "attachments": [
                                {
                                    "storage_type": "s3",
                                    "bucket": "the-doc-forensics",
                                    "object_key": "workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx",
                                    "s3_uri": "s3://the-doc-forensics/workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx",
                                    "filename": "Book_1_3.xlsx",
                                    "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                    "size_bytes": 1024,
                                    "upload_status": "UPLOADED",
                                }
                            ],
                        }
                    ],
                },
            }
        }

    def test_template_resolution_s3_attachment_fields(self):
        """Test resolving bucket, object_key, and fallback storage_path from S3 attachment."""
        # 1. Dynamic bucket resolution
        bucket = resolve_path(self.sample_context, "node_email_recv.attachments[0].bucket")
        self.assertEqual(bucket, "the-doc-forensics")

        # 2. Dynamic object_key resolution
        obj_key = resolve_path(self.sample_context, "node_email_recv.attachments[0].object_key")
        self.assertEqual(obj_key, "workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx")

        # 3. Dynamic s3_uri resolution
        s3_uri = resolve_path(self.sample_context, "node_email_recv.attachments[0].s3_uri")
        self.assertEqual(s3_uri, "s3://the-doc-forensics/workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx")

        # 4. Graceful fallback for legacy storage_path
        storage_path = resolve_path(self.sample_context, "node_email_recv.attachments[0].storage_path")
        self.assertEqual(storage_path, "s3://the-doc-forensics/workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx")

    def test_s3_download_activity_dynamic_execution(self):
        """Test S3DownloadActivity downloads with dynamic bucket & key without connection_id."""
        activity = S3DownloadActivity()

        mock_s3_client = MagicMock()
        with tempfile.TemporaryDirectory() as td:
            dummy_dest = str(Path(td) / "Book_1_3.xlsx")

            def fake_download_file(Bucket, Key, Filename):
                Path(Filename).write_bytes(b"dummy excel content")

            mock_s3_client.download_file.side_effect = fake_download_file
            mock_s3_client.head_object.return_value = {
                "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "ContentLength": 19,
                "Metadata": {"filename": "Book_1_3.xlsx"},
            }

            with patch("app.activities.s3.get_default_s3_client", return_value=mock_s3_client):
                res = asyncio.run(
                    activity.run(
                        input_data={
                            "bucket": "the-doc-forensics",
                            "object_key": "workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx",
                            "dest_path": dummy_dest,
                        },
                        config={},
                        context=self.sample_context,
                    )
                )

                self.assertTrue(res["success"], f"Failed: {res.get('error')}")
                data = res["data"]
                self.assertEqual(data["bucket"], "the-doc-forensics")
                self.assertEqual(data["object_key"], "workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx")
                self.assertEqual(data["file_path"], dummy_dest)
                self.assertTrue(Path(data["dest_path"]).is_file())

    def test_s3_download_failure_handling(self):
        """Test S3DownloadActivity gracefully handles S3 download failure."""
        activity = S3DownloadActivity()

        mock_s3_client = MagicMock()
        mock_s3_client.head_object.side_effect = Exception("NoSuchKey: Object does not exist")

        with patch("app.activities.s3.get_default_s3_client", return_value=mock_s3_client):
            res = asyncio.run(
                activity.run(
                    input_data={
                        "bucket": "the-doc-forensics",
                        "object_key": "nonexistent/key.xlsx",
                    },
                    config={},
                    context={},
                )
            )

            self.assertFalse(res["success"])
            self.assertIn("Failed to download from S3", res["error"])

    def test_http_api_request_excel_extract_multipart_s3_download(self):
        """Test HttpApiRequestActivity dynamically downloads from S3 and passes file as multipart field 'file'."""
        activity = HttpApiRequestActivity()

        mock_s3_client = MagicMock()
        with tempfile.TemporaryDirectory() as td:
            dummy_dest = Path(td) / "0_Book_1_3.xlsx"

            def fake_download_file(Bucket, Key, Filename):
                Path(Filename).write_bytes(b"PK\x03\x04test_xlsx_bytes")

            mock_s3_client.download_file.side_effect = fake_download_file
            mock_s3_client.head_object.return_value = {
                "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "ContentLength": 20,
                "Metadata": {"filename": "Book_1_3.xlsx"},
            }

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.is_success = True
            mock_response.headers = {"content-type": "application/json"}
            mock_response.json.return_value = {"extracted_data": {"items": [{"item_no": "10"}]}}
            mock_response.content = b'{"extracted_data": {"items": [{"item_no": "10"}]}}'
            mock_response.url = "https://dev.apollo.thedocforensics.com/documents/excel-extract"

            captured_kwargs = {}

            async def fake_request(*args, **kwargs):
                captured_kwargs.update(kwargs)
                return mock_response

            with patch("app.activities.http_request.get_default_s3_client", return_value=mock_s3_client), \
                 patch("httpx.AsyncClient.request", side_effect=fake_request):

                # 1. Execute with attachment dict or s3_uri
                res = asyncio.run(
                    activity.run(
                        input_data={
                            "url": "https://dev.apollo.thedocforensics.com/documents/excel-extract",
                            "method": "POST",
                            "file": {
                                "bucket": "the-doc-forensics",
                                "object_key": "workflow/a93d7cff8cf6ff57a357/0_Book_1_3.xlsx",
                                "filename": "Book_1_3.xlsx",
                            },
                        },
                        config={},
                        context={},
                    )
                )

                self.assertTrue(res["success"], f"Failed: {res.get('error')}")
                self.assertIn("files", captured_kwargs)
                files = captured_kwargs["files"]
                # Must have field name 'file'
                self.assertEqual(len(files), 1)
                self.assertEqual(files[0][0], "file")
                file_tuple = files[0][1]
                self.assertEqual(file_tuple[0], "Book_1_3.xlsx")
                self.assertEqual(file_tuple[1], b"PK\x03\x04test_xlsx_bytes")

    def test_http_api_request_auto_discovers_excel_from_receive_email_context(self):
        """Test HttpApiRequestActivity auto-identifies Excel attachment from context when calling excel-extract."""
        activity = HttpApiRequestActivity()

        mock_s3_client = MagicMock()

        def fake_download_file(Bucket, Key, Filename):
            Path(Filename).write_bytes(b"PK\x03\x04test_xlsx_bytes")

        mock_s3_client.download_file.side_effect = fake_download_file
        mock_s3_client.head_object.return_value = {
            "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "ContentLength": 20,
            "Metadata": {"filename": "Book_1_3.xlsx"},
        }

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.is_success = True
        mock_response.headers = {"content-type": "application/json"}
        mock_response.json.return_value = {"ok": True}
        mock_response.content = b'{"ok": true}'
        mock_response.url = "https://dev.apollo.thedocforensics.com/documents/excel-extract"

        captured_kwargs = {}

        async def fake_request(*args, **kwargs):
            captured_kwargs.update(kwargs)
            return mock_response

        with patch("app.activities.http_request.get_default_s3_client", return_value=mock_s3_client), \
             patch("httpx.AsyncClient.request", side_effect=fake_request):

            res = asyncio.run(
                activity.run(
                    input_data={
                        "url": "https://dev.apollo.thedocforensics.com/documents/excel-extract",
                        "method": "POST",
                    },
                    config={},
                    context=self.sample_context,
                )
            )

            self.assertTrue(res["success"], f"Failed: {res.get('error')}")
            files = captured_kwargs["files"]
            self.assertEqual(files[0][0], "file")
            self.assertEqual(files[0][1][0], "Book_1_3.xlsx")
            self.assertEqual(files[0][1][1], b"PK\x03\x04test_xlsx_bytes")

    def test_http_api_request_prevents_api_call_on_s3_download_failure(self):
        """Test that Excel Extraction API is NEVER called if S3 download fails."""
        activity = HttpApiRequestActivity()

        mock_s3_client = MagicMock()
        mock_s3_client.head_object.side_effect = Exception("S3 Access Denied")

        mock_request = AsyncMock()

        with patch("app.activities.http_request.get_default_s3_client", return_value=mock_s3_client), \
             patch("httpx.AsyncClient.request", new=mock_request):

            res = asyncio.run(
                activity.run(
                    input_data={
                        "url": "https://dev.apollo.thedocforensics.com/documents/excel-extract",
                        "method": "POST",
                        "file": "s3://the-doc-forensics/workflow/invalid/path.xlsx",
                    },
                    config={},
                    context={},
                )
            )

            self.assertFalse(res["success"])
            self.assertIn("Failed to download attachment from S3", res["error"])
            # The HTTP API Request MUST NOT have been called
            mock_request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
