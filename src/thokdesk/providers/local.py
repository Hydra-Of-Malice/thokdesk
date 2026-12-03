"""Local, deterministic readers that need no model and no network.

``PlumberPdfReader`` reads digital (text-layer) PDFs with ``pdfplumber`` and renders tables as
Markdown tables. It is the fallback behind SIE docling and the PDF path of the offline fakes.
Scanned PDFs have no text layer, so it returns an empty string for them.
"""

from __future__ import annotations

import io
import time

import pdfplumber

from thokdesk.providers.base import DocumentText, ProviderError

MAX_PAGES = 20


def _cell(value: object) -> str:
    return " ".join(str(value or "").split()).replace("|", "/")


def table_to_markdown(rows: list[list[object]]) -> str:
    """Render a list of rows (first row = header) as a Markdown table."""
    rows = [row for row in rows if any(_cell(c) for c in row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    padded = [[_cell(c) for c in row] + [""] * (width - len(row)) for row in rows]
    lines = ["| " + " | ".join(padded[0]) + " |", "|" + " --- |" * width]
    lines += ["| " + " | ".join(row) + " |" for row in padded[1:]]
    return "\n".join(lines)


def pdf_to_markdown(pdf: bytes, *, max_pages: int = MAX_PAGES) -> str:
    """Extract text (outside tables) and tables (as Markdown) from a digital PDF.

    Raises ``ProviderError`` if the bytes are not a readable PDF.
    """
    try:
        with pdfplumber.open(io.BytesIO(pdf)) as document:
            parts = [_page_markdown(page) for page in document.pages[:max_pages]]
    except Exception as exc:  # pdfminer raises a zoo of exception types
        raise ProviderError(f"pdfplumber could not read the PDF: {type(exc).__name__}") from exc
    return "\n\n".join(part for part in parts if part).strip()


def _page_markdown(page: pdfplumber.page.Page) -> str:
    tables = page.find_tables()
    remaining = page
    for table in tables:
        try:
            remaining = remaining.outside_bbox(table.bbox)
        except ValueError:
            continue
    text = (remaining.extract_text() or "").strip()
    rendered = [table_to_markdown(table.extract()) for table in tables]
    return "\n\n".join(part for part in [text, *rendered] if part)


class PlumberPdfReader:
    """``PdfReader`` for digital PDFs, backed by ``pdfplumber`` (no network, no model)."""

    name = "local:pdfplumber"

    def read_pdf(self, pdf: bytes) -> DocumentText:
        """Return the PDF's text layer as Markdown (empty for scanned PDFs)."""
        started = time.perf_counter()
        markdown = pdf_to_markdown(pdf)
        return DocumentText(
            markdown=markdown,
            provider="local",
            model="pdfplumber",
            latency_ms=(time.perf_counter() - started) * 1000,
        )
