"""Apply an approval or status stamp to a PDF page."""

from __future__ import annotations

import datetime as dt
import io
from typing import Any

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.pdfgen import canvas

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class StampPdfActivity(BaseActivity):
    """Add a structured stamp (e.g. APPROVED, REJECTED, CONFIDENTIAL) with border and date to a page."""

    activity_key = "stamp_pdf"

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
                error="'file' parameter could not be found or resolved from upstream activities for stamp_pdf",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        stamp_text = str(payload.get("text") or payload.get("stamp_text") or "APPROVED").strip().upper()
        if not stamp_text:
            return build_result(
                False,
                error="'text' parameter is required for stamp_pdf (e.g. 'APPROVED')",
                activity_key=self.activity_key,
            )

        target_page_1indexed = int(payload.get("page", 1))
        position = str(payload.get("position", "top-right")).lower().strip()
        color_name = str(payload.get("color", "red")).lower().strip()
        stamp_date = payload.get("date") or dt.date.today().strftime("%Y-%m-%d")

        # Select color
        stamp_color = colors.red
        if color_name in ("blue", "navy"):
            stamp_color = colors.blue
        elif color_name in ("green", "emerald"):
            stamp_color = colors.green
        elif color_name in ("black", "dark"):
            stamp_color = colors.black

        try:
            reader = PdfReader(str(resolved_path))
            total_pages = len(reader.pages)
            if total_pages == 0:
                return build_result(
                    False,
                    error="Input PDF contains no pages",
                    activity_key=self.activity_key,
                )

            if target_page_1indexed < 1 or target_page_1indexed > total_pages:
                return build_result(
                    False,
                    error=f"Page {target_page_1indexed} out of range. Document has {total_pages} pages (1..{total_pages})",
                    activity_key=self.activity_key,
                )

            target_idx = target_page_1indexed - 1
            writer = PdfWriter(clone_from=str(resolved_path))
            page = writer.pages[target_idx]

            width = float(page.mediabox.width)
            height = float(page.mediabox.height)

            # Compute coordinates for stamp box
            stamp_w, stamp_h = 160.0, 50.0
            margin = 30.0

            if position == "top-left":
                x = margin
                y = height - margin - stamp_h
            elif position == "bottom-left":
                x = margin
                y = margin
            elif position == "bottom-right":
                x = width - margin - stamp_w
                y = margin
            elif position == "center":
                x = (width - stamp_w) / 2.0
                y = (height - stamp_h) / 2.0
            else:  # default top-right
                x = width - margin - stamp_w
                y = height - margin - stamp_h

            packet = io.BytesIO()
            can = canvas.Canvas(packet, pagesize=(width, height))

            # Draw stamp border
            can.setStrokeColor(stamp_color)
            can.setLineWidth(2.5)
            can.roundRect(x, y, stamp_w, stamp_h, 4, stroke=1, fill=0)

            # Draw inner border
            can.setLineWidth(0.8)
            can.roundRect(x + 3, y + 3, stamp_w - 6, stamp_h - 6, 2, stroke=1, fill=0)

            # Draw text
            can.setFillColor(stamp_color)
            can.setFont("Helvetica-Bold", 14)
            can.drawCentredString(x + stamp_w / 2.0, y + stamp_h - 22, stamp_text)

            # Draw date
            can.setFont("Helvetica", 9)
            can.drawCentredString(x + stamp_w / 2.0, y + 10, f"DATE: {stamp_date}")

            can.save()
            packet.seek(0)
            stamp_reader = PdfReader(packet)
            page.merge_page(stamp_reader.pages[0])

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="stamped", extension=".pdf")

            with open(dest_path, "wb") as f_out:
                writer.write(f_out)

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "stamped_page": target_page_1indexed,
                    "stamp_text": stamp_text,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to apply stamp to PDF: {exc}",
                activity_key=self.activity_key,
            )
