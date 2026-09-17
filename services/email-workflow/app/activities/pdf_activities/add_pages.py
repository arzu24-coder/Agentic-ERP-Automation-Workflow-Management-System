"""Add or insert pages from another PDF into an existing PDF."""

from __future__ import annotations

from typing import Any

from pypdf import PdfReader, PdfWriter

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    get_output_path,
    normalize_page_indices,
    resolve_file_path,
)


class AddPagesActivity(BaseActivity):
    """Add or append pages from a source PDF into a target PDF."""

    activity_key = "add_pages"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        target_input = payload.get("file") or payload.get("target_file")
        if not target_input:
            return build_result(
                False,
                error="'file' (target PDF) parameter is required for add_pages",
                activity_key=self.activity_key,
            )

        source_input = payload.get("source_file") or payload.get("source")
        if not source_input:
            return build_result(
                False,
                error="'source_file' parameter is required for add_pages",
                activity_key=self.activity_key,
            )

        target_path = resolve_file_path(target_input)
        if not target_path or not target_path.is_file():
            return build_result(
                False,
                error=f"Target file not found: {target_input}",
                activity_key=self.activity_key,
            )

        source_path = resolve_file_path(source_input)
        if not source_path or not source_path.is_file():
            return build_result(
                False,
                error=f"Source file not found: {source_input}",
                activity_key=self.activity_key,
            )

        try:
            target_reader = PdfReader(str(target_path))
            source_reader = PdfReader(str(source_path))

            target_total = len(target_reader.pages)
            source_total = len(source_reader.pages)

            if source_total == 0:
                return build_result(
                    False,
                    error="Source PDF has no pages to add",
                    activity_key=self.activity_key,
                )

            source_pages_req = payload.get("source_pages", "all")
            try:
                source_indices = normalize_page_indices(source_pages_req, source_total)
            except ValueError as val_err:
                return build_result(
                    False,
                    error=str(val_err),
                    activity_key=self.activity_key,
                )

            if source_indices is None:
                source_indices = list(range(source_total))

            position = payload.get("position", "end")
            insert_idx = target_total  # default append to end

            if isinstance(position, str):
                pos_lower = position.strip().lower()
                if pos_lower in ("start", "beginning"):
                    insert_idx = 0
                elif pos_lower == "end":
                    insert_idx = target_total
                else:
                    try:
                        insert_idx = int(pos_lower) - 1
                    except ValueError:
                        return build_result(
                            False,
                            error=f"Invalid position value: {position!r}. Use 'beginning', 'end', or a 1-indexed page integer.",
                            activity_key=self.activity_key,
                        )
            elif isinstance(position, int):
                insert_idx = max(0, min(target_total, position - 1))

            writer = PdfWriter()
            # Add target pages before insert_idx
            for i in range(min(insert_idx, target_total)):
                writer.add_page(target_reader.pages[i])

            # Add selected source pages
            for s_idx in source_indices:
                writer.add_page(source_reader.pages[s_idx])

            # Add remaining target pages after insert_idx
            for i in range(min(insert_idx, target_total), target_total):
                writer.add_page(target_reader.pages[i])

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="combined", extension=".pdf")

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            return build_result(
                True,
                data={
                    "status": "success",
                    "file": str(dest_path),
                    "total_pages": len(writer.pages),
                    "added_pages_count": len(source_indices),
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to add pages to PDF: {exc}",
                activity_key=self.activity_key,
            )
