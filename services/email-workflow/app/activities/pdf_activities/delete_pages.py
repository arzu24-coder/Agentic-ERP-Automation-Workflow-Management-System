"""Delete specified pages from a PDF."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    normalize_page_indices,
    resolve_file_path,
    sanitize_error_for_log,
    upload_pdf_output_to_s3,
)
from app.config import logger


class DeletePagesActivity(BaseActivity):
    """Delete selected pages (1-indexed) from a PDF file."""

    activity_key = "delete_pages"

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
                error="'file' parameter could not be found or resolved from upstream activities for delete_pages",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            safe_name = resolved_path.name if resolved_path else Path(str(file_input)).name
            logger.error(
                "[DELETE_PAGES] input file not found",
                file=safe_name,
            )
            return build_result(
                False,
                error=f"Input file not found: {safe_name}",
                activity_key=self.activity_key,
            )

        pages_to_delete = payload.get("pages")
        if not pages_to_delete:
            return build_result(
                False,
                error="'pages' parameter is required for delete_pages (e.g. [2, 5])",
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

            try:
                del_indices = normalize_page_indices(pages_to_delete, total_pages)
            except ValueError as val_err:
                return build_result(
                    False,
                    error=str(val_err),
                    activity_key=self.activity_key,
                )

            if not del_indices:
                return build_result(
                    False,
                    error="No valid pages specified for deletion",
                    activity_key=self.activity_key,
                )

            del_set = set(del_indices)
            if len(del_set) >= total_pages:
                return build_result(
                    False,
                    error="Cannot delete all pages of the PDF. At least one page must remain.",
                    activity_key=self.activity_key,
                )

            writer = PdfWriter()
            for idx, page in enumerate(reader.pages):
                if idx not in del_set:
                    writer.add_page(page)

            output_filename = payload.get("output_filename") or payload.get("output_path")
            dest_path = get_output_path(output_filename, default_prefix="modified", extension=".pdf")

            if dest_path.resolve() == resolved_path.resolve():
                return build_result(
                    False,
                    error="Output file cannot be the same as the input file.",
                    activity_key=self.activity_key,
                )

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            # Return original 1-indexed page numbers that were deleted
            deleted_1_indexed = [idx + 1 for idx in sorted(del_set)]

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "remaining_pages": len(writer.pages),
                    "deleted_pages": deleted_1_indexed,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            logger.error(
                "[DELETE_PAGES] failed to delete pages",
                error=sanitize_error_for_log(exc),
            )
            return build_result(
                False,
                error="Failed to delete pages from the provided PDF.",
                activity_key=self.activity_key,
            )
