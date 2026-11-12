"""Split a PDF into multiple PDF files."""

from __future__ import annotations

from pathlib import Path
from typing import Any
import uuid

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


class SplitPdfActivity(BaseActivity):
    """Split one PDF into multiple single-page or selected-page PDFs."""

    activity_key = "split_pdf"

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
                error="'file' parameter could not be found or resolved from upstream activities for split_pdf",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            safe_name = Path(str(file_input)).name if file_input and Path(str(file_input)).name else "unknown"
            logger.error("[SPLIT_PDF] input file not found", file=safe_name)
            return build_result(
                False,
                error=f"Input file not found: {safe_name}",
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

            # If no specific pages provided or 'all', split all pages
            if page_indices is None:
                page_indices = list(range(total_pages))

            output_files = []
            stem = resolved_path.stem
            prefix = payload.get("output_prefix") or payload.get("output_filename") or stem
            if prefix.endswith(".pdf"):
                prefix = prefix[:-4]
            safe_prefix = Path(prefix).name if prefix else "part"

            exec_id = uuid.uuid4().hex[:8]

            for idx in page_indices:
                writer = PdfWriter()
                writer.add_page(reader.pages[idx])

                # Human-readable 1-indexed page number in filename with unique execution suffix
                page_num = idx + 1
                out_filename = f"{safe_prefix}_part_{page_num}_{exec_id}.pdf"
                out_path = get_output_path(out_filename)
                with open(out_path, "wb") as f_out:
                    writer.write(f_out)

                s3_info = upload_pdf_output_to_s3(out_path, activity_key=self.activity_key)
                output_files.append(s3_info["file"])

            return build_result(
                True,
                data={
                    "status": "success",
                    "files": output_files,
                    "count": len(output_files),
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            logger.error("[SPLIT_PDF] failed to split PDF", error=sanitize_error_for_log(exc))
            return build_result(
                False,
                error="Failed to split the provided PDF.",
                activity_key=self.activity_key,
            )

