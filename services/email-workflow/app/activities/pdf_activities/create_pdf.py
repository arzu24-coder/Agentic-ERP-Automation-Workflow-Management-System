"""Generate a new PDF document from structured text content."""

from __future__ import annotations

import datetime as dt
from typing import Any

from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from reportlab.lib import colors

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import get_output_path, upload_pdf_output_to_s3


class CreatePdfActivity(BaseActivity):
    """Generate a PDF file from structured text content, title, and page layout settings."""

    activity_key = "create_pdf"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        title = payload.get("title")
        content = payload.get("content")

        if not title and not content:
            return build_result(
                False,
                error="Either 'title' or 'content' is required to create a PDF",
                activity_key=self.activity_key,
            )

        page_size_str = str(payload.get("page_size", "A4")).upper().strip()
        page_size = LETTER if page_size_str == "LETTER" else A4

        try:
            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="created", extension=".pdf")

            pdf = SimpleDocTemplate(
                str(dest_path),
                pagesize=page_size,
                leftMargin=40,
                rightMargin=40,
                topMargin=40,
                bottomMargin=40,
            )

            styles = getSampleStyleSheet()
            title_style = ParagraphStyle(
                "DocTitle",
                parent=styles["Heading1"],
                fontSize=22,
                leading=26,
                textColor=colors.HexColor("#1A365D"),
                spaceAfter=14,
            )

            meta_style = ParagraphStyle(
                "DocMeta",
                parent=styles["Normal"],
                fontSize=9,
                textColor=colors.HexColor("#718096"),
                spaceAfter=20,
            )

            body_style = ParagraphStyle(
                "DocBody",
                parent=styles["Normal"],
                fontSize=11,
                leading=16,
                textColor=colors.HexColor("#2D3748"),
                spaceAfter=10,
            )

            story = []

            if title:
                safe_title = (
                    str(title)
                    .replace("&", "&amp;")
                    .replace("<", "&lt;")
                    .replace(">", "&gt;")
                )
                story.append(Paragraph(safe_title, title_style))

            created_date = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            story.append(Paragraph(f"Generated: {created_date}", meta_style))
            story.append(Spacer(1, 10))

            if content:
                if isinstance(content, str):
                    paragraphs = content.split("\n\n")
                elif isinstance(content, list):
                    paragraphs = [str(item) for item in content]
                else:
                    paragraphs = [str(content)]

                for para in paragraphs:
                    clean_para = para.strip()
                    if clean_para:
                        safe_para = (
                            clean_para.replace("&", "&amp;")
                            .replace("<", "&lt;")
                            .replace(">", "&gt;")
                            .replace("\n", "<br/>")
                        )
                        story.append(Paragraph(safe_para, body_style))
                        story.append(Spacer(1, 6))

            pdf.build(story)

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "page_size": page_size_str,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to create PDF: {exc}",
                activity_key=self.activity_key,
            )
