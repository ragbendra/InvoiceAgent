"""PDF text and table extraction utilities."""

from dataclasses import dataclass
from io import BytesIO

import pdfplumber


class PDFExtractionError(RuntimeError):
    """Base error for document extraction failures."""


class NoExtractableTextError(PDFExtractionError):
    """Raised when a PDF has no usable embedded text or table content."""


@dataclass(frozen=True)
class ExtractedPDF:
    """Text and table data extracted from a PDF document."""

    raw_text: str
    tables: list[list[list[str | None]]]


def _clean_cell(value: object) -> str | None:
    """Normalize a table cell while preserving genuinely empty cells."""

    if value is None:
        return None
    cleaned = " ".join(str(value).split())
    return cleaned or None


def extract_pdf(pdf_bytes: bytes) -> ExtractedPDF:
    """Extract page text and detected tables from PDF bytes.

    Scanned/image-only PDFs are rejected explicitly because OCR is not implemented.
    """

    if not pdf_bytes:
        raise PDFExtractionError("the uploaded PDF is empty")

    page_text: list[str] = []
    tables: list[list[list[str | None]]] = []

    try:
        with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                if text.strip():
                    page_text.append(text.strip())

                for table in page.extract_tables() or []:
                    normalized_table = [
                        [_clean_cell(cell) for cell in row]
                        for row in table
                    ]
                    if normalized_table:
                        tables.append(normalized_table)
    except Exception as exc:
        raise PDFExtractionError(f"unable to parse PDF: {exc}") from exc

    raw_text = "\n\n".join(page_text)
    if not raw_text and not tables:
        raise NoExtractableTextError(
            "no extractable text layer, OCR not implemented"
        )

    return ExtractedPDF(raw_text=raw_text, tables=tables)


def extract_text(pdf_bytes: bytes) -> str:
    """Return the embedded text layer from a PDF."""

    return extract_pdf(pdf_bytes).raw_text


def extract_tables(pdf_bytes: bytes) -> list[list[list[str | None]]]:
    """Return all tables detected across the PDF's pages."""

    return extract_pdf(pdf_bytes).tables
