"""Pending Scan-Werkstatt edits of one student's PDF (Tk-free, unit-tested).

Page identity: a real page is its *original* 1-based page number within the
PDF, a page missing in the scan is a `MissingPage` (a gap). ``order`` lists both in
the new order, so the place in ``order`` is the place in the exam - apart from
pages marked as deleted, which stay visible until the edits are applied.
Rotation, shift and deletion live in ``edits`` keyed by the same identity, so
moving a page never loses them.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.scan_page_order import MissingPage, PageKey
from korrektor.infrastructure.pdf.page_editing import PageEdit


def real_pages(pages: Iterable[PageKey]) -> list[int]:
    """The real pages among ``pages`` (original numbers), order kept."""
    return [page for page in pages if not isinstance(page, MissingPage)]


def _pattern(order: Sequence[PageKey]) -> list[int | None]:
    """``order`` with every gap as ``None``: which gap it is does not matter for "changed"."""
    return [None if isinstance(page, MissingPage) else page for page in order]


@dataclass
class PdfEditState:
    """Pending edits of one PDF. ``initial`` is the unchanged order, gaps included."""

    initial: tuple[PageKey, ...]
    order: list[PageKey]
    edits: dict[PageKey, PageEdit] = field(default_factory=dict)

    @classmethod
    def fresh(cls, page_count: int, missing_pages: Sequence[int] = ()) -> "PdfEditState":
        """Unchanged state: the PDF's pages in order, a gap at every place of ``missing_pages``."""
        pages = iter(range(1, page_count + 1))
        initial = tuple(
            MissingPage(place) if place in missing_pages else next(pages) for place in range(1, page_count + len(missing_pages) + 1)
        )
        return cls(initial=initial, order=list(initial))

    @classmethod
    def for_student(cls, student: StudentExam) -> "PdfEditState":
        """Unchanged state of a person's PDF."""
        return cls.fresh(student.pdf_page_count, student.missing_pages)

    def unchanged(self) -> "PdfEditState":
        """A new state without any edits (for "Verwerfen")."""
        return type(self)(initial=self.initial, order=list(self.initial))

    @property
    def page_count(self) -> int:
        """Number of real pages of the PDF."""
        return len(real_pages(self.initial))

    def edit_for(self, page: PageKey) -> PageEdit:
        return self.edits.get(page, PageEdit())

    def is_changed(self) -> bool:
        """True if order or gaps differ or any page is rotated/shifted/deleted."""
        return _pattern(self.order) != _pattern(self.initial) or any(edit != PageEdit() for edit in self.edits.values())

    def kept_order(self) -> list[PageKey]:
        """Pages and gaps that remain, in the new order: index + 1 is the new place in the exam."""
        return [page for page in self.order if not self.edit_for(page).deleted]

    def page_mapping(self) -> dict[int, int | None]:
        """``{original page: new place in the exam}``; deleted pages map to ``None``."""
        new_place = {page: index for index, page in enumerate(self.kept_order(), start=1)}
        return {page: new_place.get(page) for page in range(1, self.page_count + 1)}

    def missing_places(self) -> tuple[int, ...]:
        """Places in the exam that have no page after the edits."""
        return tuple(place for place, page in enumerate(self.kept_order(), start=1) if isinstance(page, MissingPage))

    def insert_gap(self, position: int) -> MissingPage:
        """Insert a new gap at the 1-based ``position`` of ``order``; what was there moves one place back."""
        used = [page.key for page in (*self.initial, *self.order) if isinstance(page, MissingPage)]
        gap = MissingPage(max(used, default=0) + 1)
        self.order.insert(position - 1, gap)
        return gap

    def remove_gap(self, gap: MissingPage) -> None:
        """Take a gap out again; the later pages move one place forward."""
        self.order.remove(gap)
        self.edits.pop(gap, None)

    def fill_gap(self, gap: MissingPage, page: PageKey) -> None:
        """Put ``page`` where ``gap`` is; the gap disappears."""
        self.order.remove(page)
        self.order[self.order.index(gap)] = page
        self.edits.pop(gap, None)
