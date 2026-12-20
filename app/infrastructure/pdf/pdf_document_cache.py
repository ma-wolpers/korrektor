"""Cache of the open student PDFs for display (S2 of the bw-gui plan, step 4.2).

Every view that shows a page (Lesemodus, Korrektur, Seitenübersicht,
Einzelseiten, Namen, Scan-Werkstatt) asks `PdfDocumentCache.document`
instead of opening the file itself - one place for "open or reuse".

Documents are opened from their bytes (`pdf_io.open_pdf`), so a cached
document holds **no file handle**: renaming or replacing the PDF on disk
never fails because it is on screen. Each access compares the file's
``(mtime_ns, size)`` with the cached one; a file changed on disk (written
back, swapped by the Scan-Werkstatt, edited elsewhere) is read again on its
own. `invalidate`/`clear` stay as the immediate release after Korrektor
itself changed or renamed files.

Memory is bounded: the cache keeps the most recently used documents up to
`MAX_CACHED_BYTES` of PDF data (file size; at least the newest document
always stays). Evicting only drops the cache's reference and never closes
the document - a view that still holds it keeps a valid object, and without
a file handle there is nothing to release early.

GRENZE: A single exam whose PDFs together exceed `MAX_CACHED_BYTES` is read
again from disk while the Seitenübersicht walks through all of them.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import fitz
from bw_gui.files import FileMissingError, file_entry

from app.infrastructure.pdf.pdf_io import open_pdf

MAX_CACHED_BYTES = 512 * 1024 * 1024
"""Byte budget of cached PDF data: a typical class (30 scans of 3-10 MB) fits completely."""


@dataclass(frozen=True)
class _Cached:
    """One cached document with the file state it was read from."""

    signature: tuple[int, int]
    document: fitz.Document


class PdfDocumentCache:
    """LRU cache ``path -> fitz.Document`` with automatic re-read of changed files."""

    def __init__(self, max_bytes: int = MAX_CACHED_BYTES) -> None:
        """Create an empty cache holding at most ``max_bytes`` of PDF data (newest document always kept)."""
        self._max_bytes = max_bytes
        self._entries: OrderedDict[Path, _Cached] = OrderedDict()

    def document(self, path: Path) -> fitz.Document:
        """The document of ``path``: cached if the file is unchanged, otherwise read (again).

        Raises:
            FileServiceError: the file is missing (``FileMissingError``) or unreadable.
            fitz.FileDataError: the file is no document PyMuPDF can open.
        """
        path = Path(path)
        entry = file_entry(path)
        if entry is None:
            self._entries.pop(path, None)
            raise FileMissingError(f"Datei fehlt: {path.name}", path=path)
        signature = (entry.mtime_ns, entry.size)
        cached = self._entries.get(path)
        if cached is not None and cached.signature == signature:
            self._entries.move_to_end(path)
            return cached.document
        document = open_pdf(path)
        self._entries[path] = _Cached(signature, document)
        self._entries.move_to_end(path)
        self._evict_over_budget()
        return document

    def invalidate(self, pdf_filenames: Iterable[str]) -> None:
        """Forget the documents whose file name is in ``pdf_filenames`` (after Korrektor changed or renamed them)."""
        names = set(pdf_filenames)
        for path in [path for path in self._entries if path.name in names]:
            del self._entries[path]

    def clear(self) -> None:
        """Forget every document (another exam opened, back to the overview, folder renamed)."""
        self._entries.clear()

    def cached_filenames(self) -> list[str]:
        """File names currently cached, least recently used first (for tests and diagnostics)."""
        return [path.name for path in self._entries]

    def _evict_over_budget(self) -> None:
        """Drop least recently used documents until the byte budget holds; the newest always stays."""
        total = sum(cached.signature[1] for cached in self._entries.values())
        while total > self._max_bytes and len(self._entries) > 1:
            _path, oldest = self._entries.popitem(last=False)
            total -= oldest.signature[1]
