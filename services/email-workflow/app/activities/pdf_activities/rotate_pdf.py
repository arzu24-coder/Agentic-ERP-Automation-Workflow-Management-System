"""Rotate pages of a PDF file."""

from __future__ import annotations

from pathlib import Path
from typing import Any
import uuid

from pypdf import PdfReader, PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    get_output_path,
    normalize_page_indices,
    resolve_file_path,
    sanitize_error_for_log,
)
from app.config import logger

VALID_ROTATION_ANGLES = (90, 180, 270)


class RotatePdfActivity(BaseActivity):
    """Rotate all or specific pages of a PDF by 90, 180, or 270 degrees."""

    activity_key = "rotate_pdf"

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
                error="'file' parameter is required for rotate_pdf",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            safe_name = Path(str(file_input)).name if file_input and Path(str(file_input)).name else "unknown"
            logger.error("[ROTATE_PDF] input file not found", file=safe_name)
            return build_result(
                False,
                error=f"Input file not found: {safe_name}",
                activity_key=self.activity_key,
            )

        raw_angle = payload.get("angle")
        if raw_angle is None or isinstance(raw_angle, bool):
            return build_result(
                False,
                error="Rotation angle must be one of: 90, 180, 270.",
                activity_key=self.activity_key,
            )

        try:
            if isinstance(raw_angle, str):
                raw_angle = raw_angle.strip()
            angle = int(raw_angle)
        except (ValueError, TypeError):
            return build_result(
                False,
                error="Rotation angle must be one of: 90, 180, 270.",
                activity_key=self.activity_key,
            )

        if angle not in VALID_ROTATION_ANGLES:
            return build_result(
                False,
                error="Rotation angle must be one of: 90, 180, 270.",
                activity_key=self.activity_key,
            )

        try:
            reader = PdfReader(str(resolved_path))
            total_pages = len(reader.pages)
            if total_pages == 0:
                return build_result(
                    False,
                    error="Input PDF contains no pages",
                    activity_key=self.activity_key,
                )

            pages_req = payload.get("pages")
            try:
                page_indices = normalize_page_indices(pages_req, total_pages)
            except ValueError as val_err:
                return build_result(
                    False,
                    error=str(val_err),
                    activity_key=self.activity_key,
                )

            if page_indices is None:
                rotate_set = set(range(total_pages))
                rotated_pages = list(range(1, total_pages + 1))
            else:
                rotate_set = set(page_indices)
                rotated_pages = [idx + 1 for idx in sorted(rotate_set)]

            writer = PdfWriter()
            for idx, page in enumerate(reader.pages):
                if idx in rotate_set:
                    page.rotate(angle)
                writer.add_page(page)

            output_filename = payload.get("output_filename") or payload.get("output_path")
            if output_filename:
                if not output_filename.lower().endswith(".pdf"):
                    output_filename = f"{output_filename}.pdf"
                dest_path = get_output_path(output_filename, default_prefix="rotated", extension=".pdf")
            else:
                dest_path = get_output_path(None, default_prefix="rotated", extension=".pdf")

            # Never overwrite the original input PDF and never silently overwrite existing files
            base_stem = dest_path.stem
            while dest_path.resolve() == resolved_path.resolve() or dest_path.exists():
                exec_id = uuid.uuid4().hex[:8]
                dest_path = get_output_path(
                    f"{base_stem}_{exec_id}.pdf",
                    default_prefix="rotated",
                    extension=".pdf",
                )

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            return build_result(
                True,
                data={
                    "status": "success",
                    "file": str(dest_path),
                    "total_pages": total_pages,
                    "rotated_pages": rotated_pages,
                    "angle": angle,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            logger.error("[ROTATE_PDF] failed to rotate PDF", error=sanitize_error_for_log(exc))
            return build_result(
                False,
                error="Failed to rotate the provided PDF.",
                activity_key=self.activity_key,
            )
