"""Compress PDF file to reduce size."""

from __future__ import annotations

from typing import Any

from pypdf import PdfReader, PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import get_output_path, resolve_file_path


class CompressPdfActivity(BaseActivity):
    """Compress a PDF by compressing streams and deduplicating identical objects."""

    activity_key = "compress_pdf"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        file_input = payload.get("file") or payload.get("file_path")
        if not file_input:
            return build_result(
                False,
                error="'file' parameter is required for compress_pdf",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        compression_level = str(payload.get("compression", "medium")).lower().strip()
        valid_levels = ("low", "medium", "high")
        if compression_level not in valid_levels:
            return build_result(
                False,
                error=f"Invalid compression level '{compression_level}'. Supported levels: {list(valid_levels)}",
                activity_key=self.activity_key,
            )

        try:
            writer = PdfWriter(clone_from=str(resolved_path))

            for page in writer.pages:
                page.compress_content_streams()

            # Deduplicate identical objects
            try:
                writer.compress_identical_objects(
                    remove_duplicates=True,
                    remove_unreferenced=True,
                )
            except TypeError:
                writer.compress_identical_objects(
                    remove_identicals=True,
                    remove_orphans=True,
                )

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="compressed", extension=".pdf")

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            original_size = resolved_path.stat().st_size
            compressed_size = dest_path.stat().st_size
            bytes_saved = max(0, original_size - compressed_size)
            is_reduced = compressed_size < original_size

            return build_result(
                True,
                data={
                    "status": "success",
                    "file": str(dest_path),
                    "compression_level": compression_level,
                    "original_size": original_size,
                    "compressed_size": compressed_size,
                    "reduced": is_reduced,
                    "bytes_saved": bytes_saved,
                    "note": (
                        f"Reduced file size by {bytes_saved} bytes"
                        if is_reduced
                        else "Output size was not reduced (PDF was already compressed or contains pre-compressed binary assets)"
                    ),
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to compress PDF: {exc}",
                activity_key=self.activity_key,
            )
