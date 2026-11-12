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
    find_upstream_pdf_file,
    get_output_path,
    resolve_file_path,
    sanitize_error_for_log,
    upload_pdf_output_to_s3,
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


def _compress_images_with_pillow(
    doc: fitz.Document,
    dpi_target: int,
    quality: int,
    color_mode: str = "original",
) -> None:
    """Downsample, convert color mode, and recompress images using Pillow."""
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
                    needs_resample = False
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
                                needs_resample = True

                    has_alpha = (
                        pil_img.mode in ("RGBA", "LA")
                        or (pil_img.mode == "P" and "transparency" in pil_img.info)
                    )

                    mode_changed = False
                    if color_mode == "grayscale":
                        if has_alpha:
                            if pil_img.mode != "LA":
                                pil_img = pil_img.convert("LA")
                                mode_changed = True
                        else:
                            if pil_img.mode != "L":
                                pil_img = pil_img.convert("L")
                                mode_changed = True
                    elif color_mode == "monochrome":
                        if pil_img.mode != "L":
                            pil_img = pil_img.convert("L")
                        pil_img = pil_img.point(lambda x: 0 if x < 128 else 255, mode="1")
                        has_alpha = False
                        mode_changed = True

                    out_io = io.BytesIO()
                    if color_mode == "monochrome" or pil_img.mode == "1":
                        pil_img.save(out_io, format="PNG", optimize=True)
                    elif has_alpha:
                        pil_img.save(out_io, format="PNG", optimize=True)
                    else:
                        if pil_img.mode not in ("RGB", "L"):
                            pil_img = pil_img.convert("RGB")
                        pil_img.save(out_io, format="JPEG", quality=quality, optimize=True)

                    recompressed_bytes = out_io.getvalue()
                    if (
                        mode_changed
                        or needs_resample
                        or len(recompressed_bytes) < len(image_bytes)
                    ):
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

        file_input = find_upstream_pdf_file(payload, context)
        if not file_input:
            return build_result(
                False,
                error="'file' parameter could not be found or resolved from upstream activities for compress_pdf",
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

        raw_compression = str(payload.get("compression", "medium")).lower().strip()
        if raw_compression not in COMPRESSION_PROFILES and raw_compression != "custom":
            return build_result(
                False,
                error=f"Invalid compression level '{raw_compression}'. Supported levels: {list(COMPRESSION_PROFILES.keys())}",
                activity_key=self.activity_key,
            )

        profile = COMPRESSION_PROFILES.get(raw_compression, COMPRESSION_PROFILES["medium"])

        # Image Resolution (DPI)
        dpi_input = payload.get("dpi") if payload.get("dpi") is not None else payload.get("image_resolution")
        if dpi_input is not None:
            try:
                dpi_target = int(dpi_input)
                if dpi_target < 30 or dpi_target > 600:
                    dpi_target = max(30, min(600, dpi_target))
            except (ValueError, TypeError):
                dpi_target = profile["dpi_target"]
        else:
            dpi_target = profile["dpi_target"]

        dpi_threshold = dpi_target + 1

        # Image Quality (%)
        quality_input = payload.get("quality") if payload.get("quality") is not None else payload.get("image_quality")
        if quality_input is not None:
            try:
                quality = int(quality_input)
                if quality < 1 or quality > 100:
                    quality = max(1, min(100, quality))
            except (ValueError, TypeError):
                quality = profile["quality"]
        else:
            quality = profile["quality"]

        # Color Mode
        raw_color_mode = str(payload.get("color_mode", "original")).lower().strip()
        if raw_color_mode in ("original", "color"):
            color_mode = "original"
        elif raw_color_mode in ("grayscale", "greyscale", "gray", "grey"):
            color_mode = "grayscale"
        elif raw_color_mode in ("monochrome", "mono", "bw", "b&w", "black_and_white", "black and white"):
            color_mode = "monochrome"
        else:
            return build_result(
                False,
                error=f"Invalid color mode '{raw_color_mode}'. Supported modes: ['original', 'grayscale', 'monochrome']",
                activity_key=self.activity_key,
            )

        output_filename = payload.get("output_filename") or "compressed.pdf"
        dest_path = get_output_path(output_filename, default_prefix="compressed", extension=".pdf")

        if dest_path.resolve() == resolved_path.resolve():
            return build_result(
                False,
                error="Output file cannot be the same as the input PDF.",
                activity_key=self.activity_key,
            )

        try:
            doc = fitz.open(str(resolved_path))

            # Apply compression, downsampling, and color conversion
            try:
                if color_mode == "monochrome":
                    # PyMuPDF rewrite_images does not support 1-bit monochrome thresholding; use Pillow directly
                    _compress_images_with_pillow(
                        doc,
                        dpi_target=dpi_target,
                        quality=quality,
                        color_mode="monochrome",
                    )
                elif color_mode == "grayscale":
                    if hasattr(doc, "rewrite_images"):
                        try:
                            doc.rewrite_images(
                                dpi_threshold=dpi_threshold,
                                dpi_target=dpi_target,
                                quality=quality,
                                set_to_gray=True,
                                lossy=True,
                                lossless=True,
                            )
                        except Exception as rewrite_err:
                            logger.warning(
                                "[COMPRESS_PDF] rewrite_images failed, falling back to manual recompression: %s",
                                sanitize_error_for_log(rewrite_err),
                            )
                    # Pillow ensures any images skipped by rewrite_images threshold are also converted to grayscale
                    _compress_images_with_pillow(
                        doc,
                        dpi_target=dpi_target,
                        quality=quality,
                        color_mode="grayscale",
                    )
                else:
                    # Original color mode
                    if hasattr(doc, "rewrite_images"):
                        try:
                            doc.rewrite_images(
                                dpi_threshold=dpi_threshold,
                                dpi_target=dpi_target,
                                quality=quality,
                                set_to_gray=False,
                                lossy=True,
                                lossless=True,
                            )
                        except Exception as rewrite_err:
                            logger.warning(
                                "[COMPRESS_PDF] rewrite_images failed, falling back to manual recompression: %s",
                                sanitize_error_for_log(rewrite_err),
                            )
                            _compress_images_with_pillow(
                                doc,
                                dpi_target=dpi_target,
                                quality=quality,
                                color_mode="original",
                            )
                    else:
                        _compress_images_with_pillow(
                            doc,
                            dpi_target=dpi_target,
                            quality=quality,
                            color_mode="original",
                        )
            except Exception as proc_err:
                logger.warning(
                    "[COMPRESS_PDF] Image processing exception, trying Pillow fallback: %s",
                    sanitize_error_for_log(proc_err),
                )
                _compress_images_with_pillow(
                    doc,
                    dpi_target=dpi_target,
                    quality=quality,
                    color_mode=color_mode,
                )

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

            # If compression didn't actually reduce size, do not replace with larger file unless color transformation was applied
            if original_size > 0 and compressed_size >= original_size:
                if color_mode == "original":
                    shutil.copy2(str(resolved_path), str(dest_path))
                    compressed_size = original_size
                    reduced = False
                    bytes_saved = 0
                    compression_percentage = 0.0
                    note = "Output size was not reduced (PDF was already optimized or did not benefit from further compression)"
                else:
                    reduced = False
                    bytes_saved = 0
                    compression_percentage = 0.0
                    note = f"Color mode converted to {color_mode}; output file size was not reduced"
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

            s3_info = upload_pdf_output_to_s3(dest_path, activity_key=self.activity_key)
            return build_result(
                True,
                data={
                    "status": "success",
                    **s3_info,
                    "compression_level": raw_compression,
                    "dpi": dpi_target,
                    "quality": quality,
                    "color_mode": color_mode,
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
