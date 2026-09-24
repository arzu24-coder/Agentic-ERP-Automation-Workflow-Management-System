"""Compress PDF file using PyMuPDF (fitz) with image recompression and deflate optimization."""

from __future__ import annotations

import io
from pathlib import Path
import shutil
from typing import Any

from PIL import Image
try:
    import pymupdf as fitz
except ImportError:
    import fitz

from app.activities.base import BaseActivity, build_result
from app.activities.pdf_activities.utils import (
    get_output_path,
    resolve_file_path,
    sanitize_error_for_log,
)
from app.config import logger

COMPRESSION_PROFILES: dict[str, dict[str, int]] = {
    "low": {
        "dpi_target": 150,
        "dpi_threshold": 151,
        "quality": 75,
    },
    "medium": {
        "dpi_target": 120,
        "dpi_threshold": 121,
        "quality": 60,
    },
    "high": {
        "dpi_target": 90,
        "dpi_threshold": 91,
        "quality": 45,
    },
}


def _compress_images_with_pillow(doc: fitz.Document, dpi_target: int, quality: int) -> None:
    """Fallback image downsampling and recompression via Pillow."""
    processed_xrefs: set[int] = set()
    for page in doc:
        image_list = page.get_images(full=True)
        for img_info in image_list:
            xref = img_info[0]
            if xref in processed_xrefs:
                continue
            processed_xrefs.add(xref)

            try:
                base_image = doc.extract_image(xref)
                if not base_image:
                    continue

                image_bytes = base_image.get("image")
                if not image_bytes:
                    continue

                with Image.open(io.BytesIO(image_bytes)) as pil_img:
                    orig_width, orig_height = pil_img.size

                    # Check displayed dimensions on page to avoid unnecessary downsampling
                    rects = page.get_image_rects(xref)
                    if rects:
                        bbox = rects[0]
                        display_width_pt = max(1.0, bbox.width)
                        display_height_pt = max(1.0, bbox.height)
                        current_dpi_x = (orig_width / display_width_pt) * 72.0
                        current_dpi_y = (orig_height / display_height_pt) * 72.0
                        current_dpi = max(current_dpi_x, current_dpi_y)

                        if current_dpi > dpi_target:
                            scale = dpi_target / current_dpi
                            new_w = max(1, int(orig_width * scale))
                            new_h = max(1, int(orig_height * scale))
                            if new_w < orig_width and new_h < orig_height:
                                pil_img = pil_img.resize((new_w, new_h), Image.Resampling.LANCZOS)

                    out_io = io.BytesIO()
                    has_alpha = (
                        pil_img.mode in ("RGBA", "LA")
                        or (pil_img.mode == "P" and "transparency" in pil_img.info)
                    )

                    if has_alpha:
                        pil_img.save(out_io, format="PNG", optimize=True)
                    else:
                        if pil_img.mode != "RGB":
                            pil_img = pil_img.convert("RGB")
                        pil_img.save(out_io, format="JPEG", quality=quality, optimize=True)

                    recompressed_bytes = out_io.getvalue()
                    if len(recompressed_bytes) < len(image_bytes):
                        page.replace_image(xref, stream=recompressed_bytes)
            except Exception as img_exc:
                logger.debug(
                    "[COMPRESS_PDF] error recompressing image xref %s: %s",
                    xref,
                    sanitize_error_for_log(img_exc),
                )


class CompressPdfActivity(BaseActivity):
    """Compress a PDF by recompressing/downsampling images and optimizing content streams."""

    activity_key = "compress_pdf"

    async def run(
        self,
        input_data: dict[str, Any],
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        payload = {**config, **input_data}

        file_input = payload.get("file") or payload.get("file_path")
        if not file_input:
            return build_result(
                False,
                error="'file' parameter is required for compress_pdf",
                activity_key=self.activity_key,
            )

        resolved_path = resolve_file_path(file_input)
        if not resolved_path or not resolved_path.is_file():
            safe_name = resolved_path.name if resolved_path else Path(str(file_input)).name
            logger.error(
                "[COMPRESS_PDF] input file not found",
                file=safe_name,
            )
            return build_result(
                False,
                error=f"Input file not found: {safe_name}",
                activity_key=self.activity_key,
            )

        compression_level = str(payload.get("compression", "medium")).lower().strip()
        if compression_level not in COMPRESSION_PROFILES:
            return build_result(
                False,
                error=f"Invalid compression level '{compression_level}'. Supported levels: {list(COMPRESSION_PROFILES.keys())}",
                activity_key=self.activity_key,
            )

        profile = COMPRESSION_PROFILES[compression_level]

        output_filename = payload.get("output_filename")
        dest_path = get_output_path(output_filename, default_prefix="compressed", extension=".pdf")

        if dest_path.resolve() == resolved_path.resolve():
            return build_result(
                False,
                error="Output file cannot be the same as the input PDF.",
                activity_key=self.activity_key,
            )

        try:
            doc = fitz.open(str(resolved_path))

            # Recompress and downsample images
            try:
                if hasattr(doc, "rewrite_images"):
                    doc.rewrite_images(
                        dpi_threshold=profile["dpi_threshold"],
                        dpi_target=profile["dpi_target"],
                        quality=profile["quality"],
                        lossy=True,
                        lossless=True,
                    )
                else:
                    _compress_images_with_pillow(doc, profile["dpi_target"], profile["quality"])
            except Exception as rewrite_err:
                logger.warning(
                    "[COMPRESS_PDF] rewrite_images failed, falling back to manual recompression: %s",
                    sanitize_error_for_log(rewrite_err),
                )
                _compress_images_with_pillow(doc, profile["dpi_target"], profile["quality"])

            # Save optimized PDF with garbage collection and deflate compression
            doc.save(
                str(dest_path),
                garbage=4,
                deflate=True,
                clean=True,
            )
            doc.close()

            original_size = resolved_path.stat().st_size
            compressed_size = dest_path.stat().st_size

            # If compression didn't actually reduce size, do not replace with larger file
            if original_size > 0 and compressed_size >= original_size:
                shutil.copy2(str(resolved_path), str(dest_path))
                compressed_size = original_size
                reduced = False
                bytes_saved = 0
                compression_percentage = 0.0
                note = "Output size was not reduced (PDF was already optimized or did not benefit from further compression)"
            elif original_size > 0 and compressed_size < original_size:
                reduced = True
                bytes_saved = original_size - compressed_size
                compression_percentage = round((bytes_saved / original_size) * 100, 2)
                note = f"Reduced file size by {bytes_saved} bytes ({compression_percentage}% reduction)"
            else:
                reduced = False
                bytes_saved = 0
                compression_percentage = 0.0
                note = "PDF has zero size"

            return build_result(
                True,
                data={
                    "status": "success",
                    "file": str(dest_path),
                    "filename": dest_path.name,
                    "compression_level": compression_level,
                    "original_size": original_size,
                    "compressed_size": compressed_size,
                    "bytes_saved": bytes_saved,
                    "compression_percentage": compression_percentage,
                    "reduced": reduced,
                    "note": note,
                },
                activity_key=self.activity_key,
            )
        except Exception as exc:
            logger.error(
                "[COMPRESS_PDF] failed to compress PDF",
                error=sanitize_error_for_log(exc),
            )
            return build_result(
                False,
                error="Failed to compress the provided PDF.",
                activity_key=self.activity_key,
            )
