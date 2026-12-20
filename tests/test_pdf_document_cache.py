"""`PdfDocumentCache` (S2): reuse, re-read on change, byte budget, no file handle (synthetic PDFs in ``tmp_path``)."""

from __future__ import annotations

import os
from pathlib import Path

import fitz
import pytest
from bw_gui.files import FileMissingError

from app.infrastructure.pdf.pdf_document_cache import PdfDocumentCache


def _build_pdf(path: Path, text: str, pages: int = 1) -> Path:
    """PDF with ``pages`` pages, each showing ``text``."""
    document = fitz.open()
    for _ in range(pages):
        document.new_page(width=200, height=300).insert_text((20, 20), text)
    document.save(path)
    document.close()
    return path


def _text(document: fitz.Document) -> str:
    return document.load_page(0).get_text().strip()


def test_unchanged_file_is_reused(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Anna.pdf", "Anna")
    cache = PdfDocumentCache()
    assert cache.document(pdf) is cache.document(pdf)


def test_file_changed_on_disk_is_read_again(tmp_path: Path) -> None:
    """Different size or time -> new document; no manual invalidate needed."""
    pdf = _build_pdf(tmp_path / "Anna.pdf", "alt")
    cache = PdfDocumentCache()
    first = cache.document(pdf)
    _build_pdf(pdf, "neu", pages=2)
    stat = pdf.stat()
    os.utime(pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    second = cache.document(pdf)
    assert second is not first
    assert _text(second) == "neu" and second.page_count == 2


def test_cached_document_holds_no_handle(tmp_path: Path) -> None:
    """Renaming a PDF that is on screen works (naming, Scan-Werkstatt); the old path is then missing."""
    pdf = _build_pdf(tmp_path / "Scan 01.pdf", "Anna")
    cache = PdfDocumentCache()
    document = cache.document(pdf)
    pdf.rename(tmp_path / "Anna.pdf")
    assert _text(document) == "Anna"
    with pytest.raises(FileMissingError, match="Scan 01.pdf"):
        cache.document(pdf)
    assert cache.cached_filenames() == []


def test_invalidate_and_clear_forget_documents(tmp_path: Path) -> None:
    anna = _build_pdf(tmp_path / "Anna.pdf", "Anna")
    ben = _build_pdf(tmp_path / "Ben.pdf", "Ben")
    cache = PdfDocumentCache()
    first_anna = cache.document(anna)
    cache.document(ben)

    cache.invalidate(["Anna.pdf"])
    assert cache.cached_filenames() == ["Ben.pdf"]
    assert cache.document(anna) is not first_anna
    cache.clear()
    assert cache.cached_filenames() == []


def test_byte_budget_drops_least_recently_used_but_never_closes(tmp_path: Path) -> None:
    """Over budget the oldest goes; an evicted document stays usable for a view that still holds it."""
    paths = [_build_pdf(tmp_path / f"{name}.pdf", name) for name in ("Anna", "Ben", "Cem")]
    size = max(path.stat().st_size for path in paths)
    cache = PdfDocumentCache(max_bytes=2 * size)
    anna = cache.document(paths[0])
    cache.document(paths[1])
    cache.document(paths[0])  # Anna used again -> Ben is now the oldest
    cache.document(paths[2])

    assert cache.cached_filenames() == ["Anna.pdf", "Cem.pdf"]
    assert not anna.is_closed


def test_newest_document_stays_even_above_budget(tmp_path: Path) -> None:
    pdf = _build_pdf(tmp_path / "Anna.pdf", "Anna", pages=3)
    cache = PdfDocumentCache(max_bytes=1)
    cache.document(pdf)
    assert cache.cached_filenames() == ["Anna.pdf"]
