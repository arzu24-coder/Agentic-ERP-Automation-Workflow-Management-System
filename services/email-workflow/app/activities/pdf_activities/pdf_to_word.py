"""Convert PDF document to Word DOCX."""

from __future__ import annotations

from typing import Any

import docx
from pypdf import PdfReader

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class PdfToWordActivity(BaseActivity):
    """Extract content from a PDF document and generate a Microsoft Word (.docx) document."""

    activity_key = "pdf_to_word"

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
                error="'file' parameter could not be found or resolved from upstream activities for pdf_to_word",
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
            if total_pages == 0:
                return build_result(
                    False,
                    error="Input PDF contains no pages",
                    activity_key=self.activity_key,
                )

            doc = docx.Document()
            doc.add_heading(f"Converted from {resolved_path.name}", level=1)

            pages_with_text = 0
            for idx, page in enumerate(reader.pages):
                page_num = idx + 1
                doc.add_heading(f"Page {page_num}", level=2)

                text = page.extract_text()
                if text and text.strip():
                    pages_with_text += 1
                    # Split text into paragraphs
                    for para in text.split("\n\n"):
                        clean_para = para.strip()
                        if clean_para:
                            doc.add_paragraph(clean_para)
                else:
                    doc.add_paragraph("[Page contains no extractable text or consists of scanned images]")

                if page_num < total_pages:
                    doc.add_page_break()

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="document", extension=".docx")

            doc.save(str(dest_path))

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "pages_converted": total_pages,
                    "pages_with_text": pages_with_text,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to convert PDF to Word: {exc}",
                activity_key=self.activity_key,
            )
