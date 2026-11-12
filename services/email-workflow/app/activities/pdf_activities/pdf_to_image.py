"""Convert PDF pages to image files (PNG / JPEG)."""

from __future__ import annotations

from typing import Any

import pymupdf

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    DOWNLOADS_DIR,
    find_upstream_pdf_file,
    normalize_page_indices,
    resolve_file_path,
    upload_pdf_output_to_s3,
)


class PdfToImageActivity(BaseActivity):
    """Render PDF pages into high-resolution images (PNG or JPEG)."""

    activity_key = "pdf_to_image"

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
                error="'file' parameter could not be found or resolved from upstream activities for pdf_to_image",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            return build_result(
                False,
                error=f"Input file not found: {file_input}",
                activity_key=self.activity_key,
            )

        img_format = str(payload.get("format", "png")).lower().strip().lstrip(".")
        if img_format == "jpeg":
            img_format = "jpg"
        if img_format not in ("png", "jpg"):
            return build_result(
                False,
                error=f"Unsupported image format '{img_format}'. Supported formats: ['png', 'jpg', 'jpeg']",
                activity_key=self.activity_key,
            )

        dpi = payload.get("dpi", 150)
        try:
            dpi = int(dpi)
            if dpi < 30 or dpi > 600:
                dpi = 150
        except (ValueError, TypeError):
            dpi = 150

        try:
            doc = pymupdf.open(str(resolved_path))
            total_pages = len(doc)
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

            if page_indices is None:
                page_indices = list(range(total_pages))

            zoom = dpi / 72.0
            mat = pymupdf.Matrix(zoom, zoom)

            stem = resolved_path.stem
            output_files = []

            for idx in page_indices:
                page = doc[idx]
                pix = page.get_pixmap(matrix=mat)

                page_num = idx + 1
                out_path = DOWNLOADS_DIR / f"{stem}_page_{page_num}.{img_format}"
                pix.save(str(out_path))
                s3_info = upload_pdf_output_to_s3(out_path, activity_key=self.activity_key)
                output_files.append(s3_info["file"])

            doc.close()

            return build_result(
                True,
                data={
                    "status": "success",
                    "files": output_files,
                    "count": len(output_files),
                    "format": img_format,
                    "dpi": dpi,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            return build_result(
                False,
                error=f"Failed to convert PDF to images: {exc}",
                activity_key=self.activity_key,
            )
