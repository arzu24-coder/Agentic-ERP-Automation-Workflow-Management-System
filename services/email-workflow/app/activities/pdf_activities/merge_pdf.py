"""Merge multiple PDF files into one PDF."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pypdf import PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    get_output_path,
    resolve_file_path,
    sanitize_error_for_log,
)
from app.config import logger


class MergePdfActivity(BaseActivity):
    """Merge two or more PDF files into a single output PDF."""

    activity_key = "merge_pdf"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        files = payload.get("files")
        if not files or not isinstance(files, list):
            return build_result(
                False,
                error="'files' parameter must be a list of at least two file paths",
                activity_key=self.activity_key,
            )

        if len(files) < 2:
            return build_result(
                False,
                error="At least two PDF files are required for merging",
                activity_key=self.activity_key,
            )

        resolved_paths = []
        for f in files:
            path = resolve_file_path(f)
            if not path or not path.is_file():
                safe_name = Path(str(f)).name if f and Path(str(f)).name else "unknown"
                logger.error("[MERGE_PDF] input file not found", file=safe_name)
                return build_result(
                    False,
                    error=f"Input file not found: {safe_name}",
                    activity_key=self.activity_key,
                )
            resolved_paths.append(path)

        output_filename = payload.get("output_filename") or payload.get("output_path")
        try:
            dest_path = get_output_path(output_filename, default_prefix="merged", extension=".pdf")
        except Exception as exc:
            logger.error("[MERGE_PDF] invalid output destination", error=sanitize_error_for_log(exc))
            return build_result(
                False,
                error="Invalid output destination path.",
                activity_key=self.activity_key,
            )

        if not dest_path:
            return build_result(
                False,
                error="Invalid output destination path.",
                activity_key=self.activity_key,
            )

        try:
            writer = PdfWriter()
            for path in resolved_paths:
                try:
                    writer.append(str(path))
                except Exception as exc:
                    logger.error(
                        "[MERGE_PDF] failed to read or append PDF",
                        file=path.name,
                        error=sanitize_error_for_log(exc),
                    )
                    return build_result(
                        False,
                        error=f"Failed to read or append PDF '{path.name}'.",
                        activity_key=self.activity_key,
                    )

            total_pages = len(writer.pages)
            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            return build_result(
                True,
                data={
                    "status": "success",
                    "file": str(dest_path),
                    "total_pages": total_pages,
                    "merged_count": len(resolved_paths),
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            logger.error("[MERGE_PDF] failed to merge PDFs", error=sanitize_error_for_log(exc))
            return build_result(
                False,
                error="Failed to merge the provided PDF files.",
                activity_key=self.activity_key,
            )
