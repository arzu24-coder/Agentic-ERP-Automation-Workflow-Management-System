"""PDF utility functions.

Extracted from old_mono_app/utils/utils.py — page counting, page-by-page
iteration, and single-page byte extraction.
"""

from __future__ import annotations

import io
from collections.abc import Generator

from pypdf import PdfReader, PdfWriter


def count_pdf_pages(file_content: bytes) -> int:
    """Return the number of pages in a PDF given its raw bytes."""
    reader = PdfReader(stream=io.BytesIO(file_content))
    return len(reader.pages)


def pdf_page_by_page(file_content: bytes) -> Generator:
    """Yield each page object from a PDF."""
    reader = PdfReader(stream=io.BytesIO(file_content))
    yield from reader.pages


def get_page_bytes(page) -> bytes:
    """Write a single PDF page to bytes."""
    output = io.BytesIO()
    writer = PdfWriter()
    writer.add_page(page)
    writer.write(output)
    return output.getvalue()
