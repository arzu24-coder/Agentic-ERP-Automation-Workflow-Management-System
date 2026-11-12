"""General PDF conversion router activity."""

from __future__ import annotations

from typing import Any

from pypdf import PdfReader

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.pdf_to_excel import PdfToExcelActivity
from app.activities.pdf_activities.pdf_to_image import PdfToImageActivity
from app.activities.pdf_activities.pdf_to_word import PdfToWordActivity
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class ConvertPdfActivity(BaseActivity):
    """Convert a PDF document to a supported target format (docx, xlsx, image/png, txt)."""

    activity_key = "convert_pdf"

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
                error="'file' parameter could not be found or resolved from upstream activities for convert_pdf",
                activity_key=self.activity_key,
            )

        target_format = str(payload.get("target_format", "")).lower().strip().lstrip(".")
        if not target_format:
            return build_result(
                False,
                error="'target_format' parameter is required for convert_pdf (e.g. 'docx', 'xlsx', 'image', 'png', 'txt')",
                activity_key=self.activity_key,
            )

        if target_format in ("docx", "doc", "word"):
            act = PdfToWordActivity()
            return await act.run(input_data, config, context)

        if target_format in ("xlsx", "xls", "excel", "csv"):
            act = PdfToExcelActivity()
            return await act.run(input_data, config, context)

        if target_format in ("image", "png", "jpg", "jpeg"):
            act = PdfToImageActivity()
            img_format = target_format if target_format in ("png", "jpg", "jpeg") else "png"
            sub_input = {**input_data, "format": img_format}
            return await act.run(sub_input, config, context)

        if target_format in ("txt", "text"):
            resolved_path = resolve_file_path(file_input)
            if not resolved_path or not resolved_path.is_file():
                return build_result(
                    False,
                    error=f"Input file not found: {file_input}",
                    activity_key=self.activity_key,
                )

            try:
                reader = PdfReader(str(resolved_path))
                text_content = []
                for idx, page in enumerate(reader.pages):
                    text = page.extract_text() or ""
                    text_content.append(f"--- Page {idx + 1} ---\n{text}")

                output_filename = payload.get("output_filename")
                dest_path = get_output_path(output_filename, default_prefix="text", extension=".txt")
                with open(dest_path, "w", encoding="utf-8") as f_out:
                    f_out.write("\n\n".join(text_content))

                s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
                return build_result(
                    True,
                    data={
                        "status": "success",
                        **s3_info,
                        "target_format": "txt",
                        "pages_extracted": len(reader.pages),
                    },
                    activity_key=self.activity_key,
                )
            except Exception as exc:
                return build_result(
                    False,
                    error=f"Failed to convert PDF to text: {exc}",
                    activity_key=self.activity_key,
                )

        return build_result(
            False,
            error=f"Unsupported target format '{target_format}'. Supported formats: ['docx', 'xlsx', 'image', 'png', 'jpg', 'txt']",
            activity_key=self.activity_key,
        )
