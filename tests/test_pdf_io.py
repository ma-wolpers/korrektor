"""`pdf_io`: the one way Korrektor opens and saves PDFs (synthetic files in ``tmp_path`` only)."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from bw_gui.files import FileAlreadyExistsError, FileMissingError, OnExisting

from korrektor.infrastructure.pdf.pdf_io import open_pdf, save_pdf


def _build_pdf(path: Path, text: str) -> Path:
    """One-page PDF with ``text`` at ``path``."""
    document = fitz.open()
    document.new_page(width=200, height=300).insert_text((20, 20), text)
    document.save(path)
    document.close()
    return path


def test_open_document_holds_no_handle_so_the_file_can_be_renamed(tmp_path: Path) -> None:
    """The reason for reading bytes: naming and the Scan-Werkstatt rename PDFs that are open for display."""
    pdf = _build_pdf(tmp_path / "Scan 01.pdf", "Anna")
    document = open_pdf(pdf)
    try:
        pdf.rename(tmp_path / "Anna.pdf")
        assert "Anna" in document.load_page(0).get_text()
    finally:
        document.close()
    assert (tmp_path / "Anna.pdf").exists()


def test_missing_file_raises_file_service_error(tmp_path: Path) -> None:
    with pytest.raises(FileMissingError):
        open_pdf(tmp_path / "fehlt.pdf")


def test_broken_and_empty_files_raise_pymupdf_errors_like_before(tmp_path: Path) -> None:
    """Same error classes as ``fitz.open(path)`` (measured 2026-12-20): callers keep their handling."""
    (tmp_path / "leer.pdf").write_bytes(b"")
    (tmp_path / "kaputt.pdf").write_bytes(b"not a pdf")
    with pytest.raises(fitz.EmptyFileError):
        open_pdf(tmp_path / "leer.pdf")
    with pytest.raises(fitz.FileDataError):
        open_pdf(tmp_path / "kaputt.pdf")


def test_save_pdf_replaces_atomically_and_keeps_the_document_open(tmp_path: Path) -> None:
    target = _build_pdf(tmp_path / "exam.pdf", "alt")
    document = open_pdf(target)
    try:
        document.new_page(width=200, height=300)
        save_pdf(document, target, garbage=4, deflate=True)
        assert not document.is_closed
    finally:
        document.close()
    with fitz.open(target) as check:
        assert check.page_count == 2
    assert [path.name for path in tmp_path.iterdir()] == ["exam.pdf"]


def test_save_pdf_with_refuse_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "Anna.pdf"
    target.write_bytes(b"fremd")
    document = fitz.open()
    document.new_page()
    try:
        with pytest.raises(FileAlreadyExistsError):
            save_pdf(document, target, on_existing=OnExisting.REFUSE)
    finally:
        document.close()
    assert target.read_bytes() == b"fremd"
