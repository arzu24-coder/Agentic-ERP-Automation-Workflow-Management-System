"""Add a customizable text watermark to a PDF."""

from __future__ import annotations

import io
from typing import Any

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    normalize_page_indices,
    resolve_file_path,
)


class WatermarkPdfActivity(BaseActivity):
    """Apply a text watermark (with customizable opacity, angle, and font size) across PDF pages."""

    activity_key = "watermark_pdf"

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
                error="'file' parameter could not be found or resolved from upstream activities for watermark_pdf",
                activity_key=self.activity_key,
            )


        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        text = payload.get("text") or payload.get("watermark_text")
        if not text or not isinstance(text, str):
            return build_result(
                False,
                error="'text' parameter is required for watermark_pdf (e.g. 'CONFIDENTIAL')",
                activity_key=self.activity_key,
            )

        try:
            opacity = float(payload.get("opacity", 0.3))
            opacity = max(0.05, min(1.0, opacity))
        except (ValueError, TypeError):
            opacity = 0.3

        try:
            rotation = float(payload.get("rotation", 45))
        except (ValueError, TypeError):
            rotation = 45.0

        try:
            font_size = int(payload.get("font_size", 48))
        except (ValueError, TypeError):
            font_size = 48

        try:
            reader = PdfReader(str(resolved_path))
            total_pages = len(reader.pages)
            if total_pages == 0:
                return build_result(
                    False,
                    error="Input PDF contains no pages",
                    activity_key=self.activity_key,
                )

            pages_req = payload.get("pages", "all")
            try:
                page_indices = normalize_page_indices(pages_req, total_pages)
            except ValueError as val_err:
                return build_result(
                    False,
                    error=str(val_err),
                    activity_key=self.activity_key,
                )

            target_set = set(page_indices) if page_indices is not None else set(range(total_pages))

            writer = PdfWriter(clone_from=str(resolved_path))

            for idx in target_set:
                page = writer.pages[idx]
                width = float(page.mediabox.width)
                height = float(page.mediabox.height)

                # Generate in-memory watermark PDF
                packet = io.BytesIO()
                can = canvas.Canvas(packet, pagesize=(width, height))
                can.setFont("Helvetica-Bold", font_size)
                can.setFillColor(colors.grey, alpha=opacity)
                can.translate(width / 2.0, height / 2.0)
                can.rotate(rotation)
                can.drawCentredString(0, 0, text)
                can.save()

                packet.seek(0)
                watermark_pdf = PdfReader(packet)
                page.merge_page(watermark_pdf.pages[0])

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="watermarked", extension=".pdf")

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            return build_result(
                True,
                data={
                    "status": "success",
                    "file": str(dest_path),
                    "watermarked_pages_count": len(target_set),
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to apply watermark: {exc}",
                activity_key=self.activity_key,
            )
