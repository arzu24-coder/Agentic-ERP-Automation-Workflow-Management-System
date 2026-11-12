"""Protect a PDF with password encryption."""

from __future__ import annotations

from typing import Any

from pypdf import PdfReader, PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class ProtectPdfActivity(BaseActivity):
    """Encrypt a PDF with a user/owner password."""

    activity_key = "protect_pdf"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        file_input = find_upstream_pdf_file(payload, context)
        if not file_input:
            return build_result(
                False,
                error="'file' parameter could not be found or resolved from upstream activities for protect_pdf",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        password = payload.get("password")
        if not password or not isinstance(password, str):
            return build_result(
                False,
                error="'password' parameter must be a non-empty string",
                activity_key=self.activity_key,
            )

        try:
            reader = PdfReader(str(resolved_path))
            writer = PdfWriter()

            for page in reader.pages:
                writer.add_page(page)

            # Encrypt with AES-256 (or standard encryption supported by pypdf)
            owner_password = payload.get("owner_password") or password
            writer.encrypt(
                user_password=password,
                owner_password=owner_password,
                algorithm="AES-256",
            )

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="protected", extension=".pdf")

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            # Never return or log password in result
            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "is_encrypted": True,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to encrypt PDF: {exc}",
                activity_key=self.activity_key,
            )
