"""The one way Korrektor opens and saves PDF files on disk (`bw_gui.files` underneath).

Opening reads the whole file into memory (`read_bytes`) and hands PyMuPDF the
bytes. The document then holds **no file handle**, so the PDF on disk can be
renamed, replaced or moved while it is open (naming, Scan-Werkstatt,
`pdf_replacement`) - on Windows an open handle would block exactly that.
Saving serialises the document in memory and writes it atomically next to
the target (`atomic_write_bytes`): the target is either the old or the new
file, never half of one.

Measured with PyMuPDF 1.27 (`docs/DEVELOPMENT_LOG.md`, 2026-12-20): opening
from bytes behaves like opening the path for valid, encrypted, empty and
broken PDFs and for images; only ``Document.name`` is ``None``. A missing or
unreadable file raises `bw_gui.files.FileServiceError` instead of PyMuPDF's
own ``FileNotFoundError``.

GRENZE: RAM = size of every open PDF (scan PDFs of one exam: a few MB each).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import fitz
from bw_gui.files import OnExisting, atomic_write_bytes, read_bytes


def open_pdf(path: Path) -> fitz.Document:
    """Open ``path`` from its bytes; the caller closes the document.

    Raises:
        FileServiceError: the file is missing, locked or unreadable.
        fitz.FileDataError: the bytes are no document PyMuPDF can open
            (``EmptyFileError`` for an empty file).
    """
    return open_pdf_bytes(read_bytes(path))


def open_pdf_bytes(data: bytes) -> fitz.Document:
    """Open a PDF already read into memory (by `open_pdf` or the preloader of `PdfDocumentCache`).

    Raises:
        fitz.FileDataError: ``data`` is no document PyMuPDF can open.
    """
    return fitz.open(stream=data)


def save_pdf(
    document: fitz.Document, target: Path, *, on_existing: OnExisting = OnExisting.REPLACE, **save_options: Any
) -> None:
    """Write ``document`` atomically to ``target``; ``save_options`` go to ``Document.tobytes``.

    ``tobytes`` takes the same options as ``Document.save`` (e.g.
    ``garbage=4, deflate=True``). The document stays open; closing it is the
    caller's job. With ``on_existing=REFUSE`` an existing target is never
    overwritten (`FileAlreadyExistsError`).

    Raises:
        FileServiceError: the target folder could not be created or the file not
            published (locked, write-protected, exists with ``REFUSE`` ...).
    """
    atomic_write_bytes(target, document.tobytes(**save_options), on_existing=on_existing)
