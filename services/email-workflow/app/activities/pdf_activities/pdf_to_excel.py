"""Convert tabular/structured PDF content to Excel XLSX."""

from __future__ import annotations

import re
from typing import Any

import openpyxl
import pymupdf
from openpyxl.styles import Font, PatternFill

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class PdfToExcelActivity(BaseActivity):
    """Extract tabular data or structured text from a PDF and generate an Excel (.xlsx) file."""

    activity_key = "pdf_to_excel"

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
                error="'file' parameter could not be found or resolved from upstream activities for pdf_to_excel",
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
            doc = pymupdf.open(str(resolved_path))
            total_pages = len(doc)
            if total_pages == 0:
                return build_result(
                    False,
                    error="Input PDF contains no pages",
                    activity_key=self.activity_key,
                )

            wb = openpyxl.Workbook()
            # Remove default active sheet later if we create custom ones
            default_sheet = wb.active
            default_sheet.title = "Page 1"

            total_tables_found = 0
            header_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
            header_font = Font(bold=True)

            for page_idx in range(total_pages):
                page = doc[page_idx]
                page_num = page_idx + 1

                if page_num == 1:
                    ws = default_sheet
                else:
                    ws = wb.create_sheet(title=f"Page {page_num}")

                # Try PyMuPDF structured table extraction
                tables = []
                try:
                    tabs = page.find_tables()
                    if tabs and tabs.tables:
                        tables = tabs.tables
                except Exception:
                    tables = []

                current_row = 1

                if tables:
                    for t_idx, table in enumerate(tables, 1):
                        total_tables_found += 1
                        ws.cell(row=current_row, column=1, value=f"Table {t_idx} (Page {page_num})").font = header_font
                        current_row += 1

                        table_data = table.extract()
                        for r_idx, row in enumerate(table_data):
                            for c_idx, cell_value in enumerate(row, 1):
                                cell = ws.cell(row=current_row, column=c_idx, value=cell_value or "")
                                if r_idx == 0:
                                    cell.fill = header_fill
                                    cell.font = header_font
                            current_row += 1
                        current_row += 1  # blank line between tables
                else:
                    # Fallback: extract text lines and split on multi-space or tabs
                    raw_text = page.get_text()
                    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

                    if not lines:
                        ws.cell(row=1, column=1, value="[No extractable text or table data found on this page]")
                    else:
                        for line in lines:
                            # Split on multiple spaces, tabs, or common CSV delimiters if present
                            parts = re.split(r"\s{2,}|\t", line)
                            if len(parts) == 1 and "," in line and not line.startswith("{"):
                                parts = [p.strip() for p in line.split(",")]

                            for c_idx, part in enumerate(parts, 1):
                                ws.cell(row=current_row, column=c_idx, value=part)
                            current_row += 1

                # Auto-adjust column widths
                for col in ws.columns:
                    max_len = max((len(str(cell.value or "")) for cell in col), default=0)
                    col_letter = openpyxl.utils.get_column_letter(col[0].column)
                    ws.column_dimensions[col_letter].width = max(max_len + 3, 10)

            doc.close()

            output_filename = payload.get("output_filename")
            dest_path = get_output_path(output_filename, default_prefix="data", extension=".xlsx")
            wb.save(str(dest_path))

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "sheets_created": total_pages,
                    "tables_extracted": total_tables_found,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to convert PDF to Excel: {exc}",
                activity_key=self.activity_key,
            )
