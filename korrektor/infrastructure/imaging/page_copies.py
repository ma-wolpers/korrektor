"""Auto-Justierung: which pages of a person are the same physical sheet, scanned twice?

After a Nachscan with the complete submission most pages are there twice, from two
scanners: other gray of the paper, other sharpness, about a per cent larger, a
little askew. Such a second copy is proposed for deletion, so only
a certain one counts (`same_sheet`):

1. Laid exactly on each other (`print_scale.fit_scale`), the content of each page is on the
   other one (`print_check.print_presence`, in both directions). Another person's or
   another try's handwriting on the same Grundseite fails here.
2. Neither page has writing where the other one has none (`_has_more`). A share of
   the whole page can never show that one word was added; this can.

Synthetic pages, 2026-12-31: 68 of 72 second copies found, none of 66 pairs with
other handwriting. GRENZE: a word added right on top of print or other writing is
not noticed (2 of 62), nor is anything smaller than a letter; and two almost empty copies
of the same page, handed out twice, look like one sheet. So the pages are only proposed
for deletion, and stay visible until the teacher applies the edits.
"""

from __future__ import annotations

from collections.abc import Generator, Sequence
from itertools import combinations

import numpy as np

from korrektor.core.domain.scan_page_order import SlotAssignment
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.adjust_effort import COPY, UNLIKE
from korrektor.infrastructure.imaging.components import find_components
from korrektor.infrastructure.imaging.page_content import content_mask
from korrektor.infrastructure.imaging.page_raster import fit_to_shape
from korrektor.infrastructure.imaging.print_check import print_pattern, print_presence, scan_ink, thicken
from korrektor.infrastructure.imaging.print_scale import fit_scale, laid_view, straight_view
from korrektor.infrastructure.imaging.registration import similarity
from korrektor.infrastructure.imaging.scan_pages import Reference, ScannedPage


Pair = tuple[ScannedPage, ScannedPage]


def copy_pairs(pages: Sequence[ScannedPage], assignment: SlotAssignment) -> list[Pair]:
    """``(page to keep, possible second copy)`` among the pages of one person.

    Compared are a "doppelt?" page with the page that is its Grundseite, and the pages
    without Grundseite (extra sheets) with each other. A page is kept if it has
    correction marks, otherwise the old one, otherwise the earlier one; of two pages
    with marks, or two fixed ones, neither goes.
    """
    by_number = {page.page: page for page in pages if not page.blank}
    loose = [page for number, page in by_number.items() if number not in assignment.slot_of and number not in assignment.rival_of]
    pairs = [(by_number[page], by_number[assignment.holder_of(page)]) for page in assignment.rival_of] + list(combinations(loose, 2))
    ordered = [sorted(pair, key=lambda page: (not page.marked, page.new, page.page)) for pair in pairs]
    return [(kept, other) for kept, other in ordered if not (other.marked or other.fixed)]


def pair_cost(pair: Pair, assignment: SlotAssignment) -> float:
    """What comparing the pair will roughly cost (`adjust_effort`): extra sheets are mostly dismissed at first sight."""
    return COPY if {page.page for page in pair} & set(assignment.rival_of) else UNLIKE


def find_copies(pairs: Sequence[Pair]) -> Generator[Pair, None, dict[int, int]]:
    """``{second copy: page to keep}`` for the `copy_pairs` of one person; yields every pair once it is compared.

    Every page is kept or dropped for at most one other: a sheet is in each scan
    once, a third similar page is something else.
    """
    certain = []
    for kept, other in pairs:
        presence = same_sheet(kept, other)
        if presence is not None:
            certain.append((presence, other.page, kept.page))
        yield kept, other
    copies: dict[int, int] = {}
    for _presence, dropped_page, kept_page in sorted(certain, key=lambda item: (-item[0], item[1])):
        if not {dropped_page, kept_page} & {*copies, *copies.values()}:
            copies[dropped_page] = kept_page
    return copies


def same_sheet(kept: ScannedPage, other: ScannedPage) -> float | None:
    """How much of each page is on the other (0..1) if both are certainly scans of the same sheet, else ``None`` (module docstring)."""
    reference = Reference(straight_view(kept), kept.landscape)
    pattern = print_pattern(reference)
    if len(pattern.blocks) < tuning.COPY_MIN_BLOCKS:
        return None
    chosen = other.quarter
    lying, needed = other.landscape != (chosen % 180 != 0), pattern.shape[1] > pattern.shape[0]
    try:
        for turn in (0.0, 180.0) if lying == needed else (90.0, -90.0):
            other.quarter = chosen + turn
            view = fit_to_shape(straight_view(other), pattern.shape)
            if similarity(reference.signature, Reference(view, kept.landscape).signature) < tuning.MATCH_SAME_PAGE_SCORE:
                continue
            view = laid_view(other, *fit_scale(reference.raster, other, search=False), pattern.shape)
            back = print_pattern(Reference(view, kept.landscape))
            presence = min(print_presence(pattern, scan_ink(view, pattern.shape)), print_presence(back, scan_ink(reference.raster, pattern.shape)))
            if presence >= tuning.COPY_MIN_PRESENCE and not _has_more(reference.raster, view) and not _has_more(view, reference.raster):
                return presence
        return None
    finally:
        other.quarter = chosen


def _has_more(page: np.ndarray, other: np.ndarray) -> bool:
    """Whether ``page`` has writing where ``other``, laid onto it, has nothing nearby.

    Only areas as high and wide as a letter count: the printed lines of one scan can be
    taken for full-length lines in the other, where it lies straighter.
    """
    near = thicken(content_mask(other, tuning.PRINT_SCAN_CONTRAST), tuning.COPY_NEAR_PX)
    alone = find_components(content_mask(page, tuning.PRINT_CONTRAST) & ~near)
    return bool((np.minimum(alone.width, alone.height) >= tuning.COPY_LETTER_PX).any())
