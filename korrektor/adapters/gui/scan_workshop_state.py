"""Pending Scan-Werkstatt edits of one student's PDF (Tk-free, unit-tested).

Page identity: a real page is its *original* 1-based page number within the
PDF, a page missing in the scan is a `MissingPage` (a gap). A page from another file
(brought back from a backup, or handed over by another person) gets the next number above
those of the PDF; ``added`` says where it lies. ``order`` lists all of them in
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
from korrektor.infrastructure.pdf.page_editing import PageEdit, PageSource


def real_pages(pages: Iterable[PageKey]) -> list[int]:
    """The real pages among ``pages`` (original numbers), order kept."""
    return [page for page in pages if not isinstance(page, MissingPage)]


def _pattern(order: Sequence[PageKey]) -> list[int | None]:
    """``order`` with every gap as ``None``: which gap it is does not matter for "changed"."""
    return [None if isinstance(page, MissingPage) else page for page in order]


@dataclass
class PdfEditState:
    """Pending edits of one PDF. ``initial`` is the unchanged order, gaps included.

    ``added`` only grows: undo and redo exchange ``order``, so a number that was
    given once must keep its meaning.
    """

    initial: tuple[PageKey, ...]
    order: list[PageKey]
    edits: dict[PageKey, PageEdit] = field(default_factory=dict)
    added: dict[int, PageSource] = field(default_factory=dict)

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
        return type(self)(initial=self.initial, order=list(self.initial), added=self.added)

    @property
    def page_count(self) -> int:
        """Number of real pages of the PDF."""
        return len(real_pages(self.initial))

    def edit_for(self, page: PageKey) -> PageEdit:
        return self.edits.get(page, PageEdit())

    def is_changed(self) -> bool:
        """True if order or gaps differ or any page is rotated/shifted/deleted; an added page that is deleted again counts for nothing."""
        dropped = {page for page in self.added if self.edit_for(page).deleted}
        order = [page for page in self.order if page not in dropped]
        return _pattern(order) != _pattern(self.initial) or any(edit != PageEdit() for page, edit in self.edits.items() if page not in dropped)

    def kept_order(self) -> list[PageKey]:
        """Pages and gaps that remain, in the new order: index + 1 is the new place in the exam."""
        return [page for page in self.order if not self.edit_for(page).deleted]

    def page_mapping(self) -> dict[int, int | None]:
        """``{original page: new place in the exam}``; deleted, replaced and handed over pages map to ``None``, added ones have no old place."""
        new_place = {page: index for index, page in enumerate(self.kept_order(), start=1)}
        return {page: new_place.get(page) for page in range(1, self.page_count + 1)}

    def missing_places(self) -> tuple[int, ...]:
        """Places in the exam that have no page after the edits."""
        return tuple(place for place, page in enumerate(self.kept_order(), start=1) if isinstance(page, MissingPage))

    def added_places(self) -> frozenset[int]:
        """Places in the exam that get a page from another file."""
        return frozenset(place for place, page in enumerate(self.kept_order(), start=1) if page in self.added)

    def add_page(self, source: PageSource) -> None:
        """Append a page of a backup."""
        self.order.append(self.new_number(source))

    def new_number(self, source: PageSource) -> int:
        """The number a page of another file has from now on; it is not in the order yet."""
        number = self.page_count + len(self.added) + 1
        self.added[number] = source
        return number

    def replace_all(self, sources: Sequence[PageSource], missing_pages: Sequence[int]) -> None:
        """Put the pages of a backup in the place of everything there is now, with the gaps known then."""
        self.order, self.edits = [], {}
        for page in type(self).fresh(len(sources), missing_pages).initial:
            if isinstance(page, MissingPage):
                self.insert_gap(len(self.order) + 1)
            else:
                self.add_page(sources[page - 1])

    def page_label(self, page: PageKey) -> str:
        """How lists name a real page: its number in the PDF, or "+2" for page 2 of a backup."""
        source = self.added.get(page)
        return str(page) if source is None else f"+{source.page_number}"

    def new_gap(self) -> MissingPage:
        """A gap that is not in the order yet, different from all others of this person."""
        used = [page.key for page in (*self.initial, *self.order) if isinstance(page, MissingPage)]
        return MissingPage(max(used, default=0) + 1)

    def insert_gap(self, position: int) -> MissingPage:
        """Insert a new gap at the 1-based ``position`` of ``order``; what was there moves one place back."""
        gap = self.new_gap()
        self.order.insert(position - 1, gap)
        return gap

    def remove_gap(self, gap: MissingPage) -> None:
        """Take a gap out again; the later pages move one place forward."""
        self.order.remove(gap)
        self.edits.pop(gap, None)
