"""Unlock an encrypted PDF using its password."""

from __future__ import annotations

from typing import Any

from pypdf import PdfReader, PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import find_upstream_pdf_file, get_output_path, resolve_file_path


class UnlockPdfActivity(BaseActivity):
    """Remove password encryption from a PDF when supplied with the valid password."""

    activity_key = "unlock_pdf"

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
                error="'file' parameter could not be found or resolved from upstream activities for unlock_pdf",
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
                error="'password' parameter is required to unlock PDF",
                activity_key=self.activity_key,
            )

        try:
            reader = PdfReader(str(resolved_path))

            if not reader.is_encrypted:
                return build_result(
                    True,
                    data={
                        "status": "success",
                        "file": str(resolved_path),
                        "message": "PDF was not encrypted; returned original file",
                    },
                    activity_key=self.activity_key,
                )

            decrypt_result = reader.decrypt(password)
            # decrypt returns 0/False on failure, or 1 (user) / 2 (owner) on success
            if not decrypt_result or int(decrypt_result) == 0:
                return build_result(
                    False,
                    error="Incorrect password for encrypted PDF",
                    activity_key=self.activity_key,
                )

            writer = PdfWriter()
            for page in reader.pages:
                writer.add_page(page)

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="unlocked", extension=".pdf")

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            return build_result(
                True,
                data={
                    "status": "success",
                    "file": str(dest_path),
                    "is_encrypted": False,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to unlock PDF: {exc}",
                activity_key=self.activity_key,
            )
