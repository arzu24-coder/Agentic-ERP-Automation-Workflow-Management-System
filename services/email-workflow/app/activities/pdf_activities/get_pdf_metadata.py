"""Extract document metadata from a PDF file."""

from __future__ import annotations

from typing import Any

from pypdf import PdfReader

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import extract_s3_ref, find_upstream_pdf_file, resolve_file_path


class GetPdfMetadataActivity(BaseActivity):
    """Retrieve metadata information from a PDF file without inventing nonexistent fields."""

    activity_key = "get_pdf_metadata"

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
                error="'file' parameter could not be found or resolved from upstream activities for get_pdf_metadata",
                activity_key=self.activity_key,
            )


        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        try:
            reader = PdfReader(str(resolved_path))
            total_pages = len(reader.pages)
            raw_meta = reader.metadata

            metadata: dict[str, Any] = {
                "pages": total_pages,
                "is_encrypted": reader.is_encrypted,
            }

            if raw_meta:
                if raw_meta.title:
                    metadata["title"] = str(raw_meta.title)
                if raw_meta.author:
                    metadata["author"] = str(raw_meta.author)
                if raw_meta.subject:
                    metadata["subject"] = str(raw_meta.subject)
                if raw_meta.creator:
                    metadata["creator"] = str(raw_meta.creator)
                if raw_meta.producer:
                    metadata["producer"] = str(raw_meta.producer)
                if raw_meta.creation_date:
                    metadata["creation_date"] = str(raw_meta.creation_date)
                if raw_meta.modification_date:
                    metadata["modification_date"] = str(raw_meta.modification_date)

            file_stat = resolved_path.stat()
            metadata["file_size_bytes"] = file_stat.st_size

            s3_ref = extract_s3_ref(file_input)
            display_file = s3_ref["s3_uri"] if s3_ref else str(resolved_path)
            data_out: dict[str, Any] = {
                "status": "success",
                "file": display_file,
                "file_path": display_file,
                "filename": resolved_path.name,
                "metadata": metadata,
            }
            if s3_ref:
                data_out.update(s3_ref)
                data_out["storage_type"] = "s3"

            return build_result(
                True,
                data=data_out,
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to extract PDF metadata: {exc}",
                activity_key=self.activity_key,
            )
