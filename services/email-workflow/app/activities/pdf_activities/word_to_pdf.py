"""Convert Microsoft Word (.docx) documents to PDF."""

from __future__ import annotations

from typing import Any

import docx
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib import colors

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class WordToPdfActivity(BaseActivity):
    """Convert a Word (.docx) document into a standard PDF document."""

    activity_key = "word_to_pdf"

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
                error="'file' parameter could not be found or resolved from upstream activities for word_to_pdf",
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
            doc = docx.Document(str(resolved_path))
            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="converted", extension=".pdf")

            pdf_doc = SimpleDocTemplate(
                str(dest_path),
                pagesize=A4,
                leftMargin=40,
                rightMargin=40,
                topMargin=40,
                bottomMargin=40,
            )

            styles = getSampleStyleSheet()
            normal_style = styles["Normal"]
            heading1_style = styles["Heading1"]
            heading2_style = styles["Heading2"]
            story = []

            # Extract docx elements (paragraphs and tables)
            for element in doc.element.body:
                tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag

                if tag == "p":
                    # Paragraph
                    p_text = "".join(element.itertext()).strip()
                    if p_text:
                        # Check if heading style
                        p_style = normal_style
                        style_name = element.xpath("./w:pPr/w:pStyle/@w:val")
                        if style_name and "heading1" in style_name[0].lower():
                            p_style = heading1_style
                        elif style_name and "heading" in style_name[0].lower():
                            p_style = heading2_style

                        # Sanitize xml for reportlab
                        safe_text = (
                            p_text.replace("&", "&amp;")
                            .replace("<", "&lt;")
                            .replace(">", "&gt;")
                        )
                        story.append(Paragraph(safe_text, p_style))
                        story.append(Spacer(1, 8))

                elif tag == "tbl":
                    # Table
                    table_data = []
                    for row in element.xpath("./w:tr"):
                        row_data = []
                        for cell in row.xpath("./w:tc"):
                            c_text = "".join(cell.itertext()).strip()
                            safe_c = (
                                c_text.replace("&", "&amp;")
                                .replace("<", "&lt;")
                                .replace(">", "&gt;")
                            )
                            row_data.append(Paragraph(safe_c, normal_style))
                        if row_data:
                            table_data.append(row_data)

                    if table_data:
                        t = Table(table_data)
                        t.setStyle(
                            TableStyle(
                                [
                                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                                    ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                                ]
                            )
                        )
                        story.append(t)
                        story.append(Spacer(1, 10))

            if not story:
                story.append(Paragraph("[Empty Word document]", normal_style))

            pdf_doc.build(story)

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to convert Word to PDF: {exc}",
                activity_key=self.activity_key,
            )
