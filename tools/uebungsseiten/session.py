"""The merged page sequence and what the user decided per page (no Tk, no PyMuPDF, no files)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

MAX_CUT = 0.99
"""Lowest possible cut (fraction of the page height): a strip of the page always remains."""


@dataclass
class PracticePage:
    """One page of the sequence.

    Attributes:
        pdf: The open merged document the page lies in (opaque here).
        pdf_page: 1-based page number in ``pdf``.
        document: Running number of the source PDF; the only trace of the source in the export.
        document_page: 1-based page number within that source PDF.
        source_name: File name of the source, shown in the window only (may contain a student's name).
        cut: Fraction of the page height above which everything is removed; ``None`` = whole page.
        dropped: The page is left out of the export.
    """

    pdf: Any
    pdf_page: int
    document: int
    document_page: int
    source_name: str
    cut: float | None = None
    dropped: bool = False


class PracticeSession:
    """All opened pages in order, the current one, and whether decisions are not exported yet."""

    def __init__(self) -> None:
        """Start without pages."""
        self.pages: list[PracticePage] = []
        self.index = 0
        self.unsaved = False
        self._documents = 0

    @property
    def current(self) -> PracticePage | None:
        """The page on screen, ``None`` before the first PDF."""
        return self.pages[self.index] if self.pages else None

    def add(self, pdf: Any, sources: Sequence[tuple[str, int]]) -> None:
        """Append the pages of the merged ``pdf`` and show its first page.

        Args:
            pdf: The merged document.
            sources: ``(file name, page count)`` per source PDF, in merge order.
        """
        first_new = len(self.pages)
        pdf_page = 0
        for name, page_count in sources:
            self._documents += 1
            for document_page in range(1, page_count + 1):
                pdf_page += 1
                self.pages.append(PracticePage(pdf, pdf_page, self._documents, document_page, name))
        self.index = first_new if first_new < len(self.pages) else self.index

    def step(self, delta: int) -> None:
        """Turn ``delta`` pages, stopping at both ends."""
        self.index = max(0, min(len(self.pages) - 1, self.index + delta))

    def set_cut(self, fraction: float | None) -> None:
        """Set (or with ``None`` remove) the cut of the current page; a cut also brings a dropped page back."""
        page = self.current
        if page is None:
            return
        page.cut = None if fraction is None else max(0.0, min(MAX_CUT, fraction))
        if fraction is not None:
            page.dropped = False
        self.unsaved = True

    def toggle_dropped(self) -> None:
        """Leave the current page out of the export, or take it back in."""
        if self.current is not None:
            self.current.dropped = not self.current.dropped
            self.unsaved = True

    def exported_pages(self) -> list[PracticePage]:
        """The pages the export writes."""
        return [page for page in self.pages if not page.dropped]

    def uncut_indices(self) -> list[int]:
        """Positions of pages that would be exported whole, i.e. possibly with a name on them."""
        return [index for index, page in enumerate(self.pages) if not page.dropped and page.cut is None]
