"""Auto-Justierung, last step: scale and shift that lay every page of a Grundseite on the others.

`place_pages` goes through the Grundseiten one by one:

- With template: every page onto the template page with the printer's scale
  (`print_scale.fit_scale`: the template is the printed exam, so its size is the right one).
- Without template: onto the median of all its pages (handwriting drops out), shift only.
  GRENZE: a scaled print stays scaled; nothing there says which size is right.
- With "Nur neue Seiten" some pages are fixed (`ScannedPage.fixed`). They hold the
  correction and the Bereiche, so they say where a page belongs, even if they
  do not lie exactly on the template: the new pages go where the fixed ones
  lie (`Lie`). Without a template the fixed pages say the right size too,
  another scanner may differ by about a per cent.
"""

from __future__ import annotations

from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass
from statistics import median

import numpy as np

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.adjust_effort import FINE_FIT, FIT, SHIFT
from korrektor.infrastructure.imaging.print_scale import fit_scale
from korrektor.infrastructure.imaging.scan_pages import Reference, ScannedPage, common_part, shift_to

PageId = tuple[str, int]
"""``(pdf, original page)``."""

Placement = tuple[float, tuple[float, float]]
"""``(scale, offset in points)`` as a `PageEdit` has them."""


@dataclass(frozen=True)
class Lie:
    """Where a point of the Grundseite lies on the fixed pages: ``scale · point + (x, y)``, in points from the top left."""

    scale: float
    x: float
    y: float

    @classmethod
    def of_fixed(cls, page: ScannedPage, placement: Placement) -> "Lie":
        """The lie of one fixed page, from the ``placement`` that would lay it onto the Grundseite (its inverse)."""
        scale, (dx, dy) = placement
        return cls(1 / scale, page.width / 2 - (page.width / 2 + dx) / scale, page.height / 2 - (page.height / 2 + dy) / scale)

    @classmethod
    def usual(cls, lies: Sequence["Lie"]) -> "Lie":
        """The median of several fixed pages: one that lies askew does not count."""
        return cls(median(lie.scale for lie in lies), median(lie.x for lie in lies), median(lie.y for lie in lies))

    def carry(self, page: ScannedPage, placement: Placement) -> Placement:
        """The placement that lays ``page`` where the fixed pages lie, from the one that would lay it onto the Grundseite."""
        scale, (dx, dy) = placement
        whole = self.scale * scale
        if abs(whole - 1.0) < tuning.MIN_SCALE_CHANGE:
            whole = 1.0
        x = self.scale * (page.width / 2 + dx) + self.x - page.width / 2
        y = self.scale * (page.height / 2 + dy) + self.y - page.height / 2
        return round(whole, 4), (x, y)


@dataclass(frozen=True)
class _SlotWork:
    """What is to do for one Grundseite: pages to lay down, fixed ones to measure, and whether the median of all is the target."""

    raster: np.ndarray
    members: list[ScannedPage]
    moving: list[ScannedPage]
    fixed: list[ScannedPage]
    median: bool

    def costs(self, with_template: bool) -> tuple[float, float]:
        """``(per page for the median, per page laid down or measured)``, see `adjust_effort`."""
        return SHIFT if self.median else 0, FIT if with_template else FINE_FIT if self.fixed else SHIFT


def place_pages(
    pages: Sequence[ScannedPage], slot_of: Mapping[PageId, int], references: Sequence[Reference], *, with_template: bool
) -> Generator[float, None, dict[PageId, Placement]]:
    """``(scale, offset)`` of every page that is a Grundseite and not fixed (module docstring); yields the share done after every page."""
    works = _works(pages, slot_of, references, with_template)
    total = placement_cost(pages, slot_of, references, with_template=with_template)
    done = 0.0
    placements: dict[PageId, Placement] = {}
    for work in works:
        first_cost, cost = work.costs(with_template)
        target, lies = work.raster, []
        if work.median:
            first = []
            for page in work.members:
                first.append(shift_to(target, page))
                done += first_cost
                yield done / total
            target = common_part(work.members, first, target.shape)
        for page in (*work.fixed, *work.moving):
            measured = fit_scale(target, page, search=with_template) if with_template or work.fixed else (1.0, shift_to(target, page))
            if page.fixed:
                lies.append(Lie.of_fixed(page, measured))
            else:
                placements[(page.pdf, page.page)] = Lie.usual(lies).carry(page, measured) if lies else measured
            page.drop_views(keep_chosen=False)
            done += cost
            yield done / total
    return placements


def placement_cost(pages: Sequence[ScannedPage], slot_of: Mapping[PageId, int], references: Sequence[Reference], *, with_template: bool) -> float:
    """What `place_pages` will roughly take (`adjust_effort`)."""
    total = 0.0
    for work in _works(pages, slot_of, references, with_template):
        first_cost, cost = work.costs(with_template)
        total += len(work.members) * first_cost + (len(work.fixed) + len(work.moving)) * cost
    return total


def _works(pages: Sequence[ScannedPage], slot_of: Mapping[PageId, int], references: Sequence[Reference], with_template: bool) -> list[_SlotWork]:
    """The Grundseiten with at least one page to lay down."""
    works = (_work_for(pages, slot_of, slot, reference, with_template) for slot, reference in enumerate(references))
    return [work for work in works if work.moving]


def _work_for(pages: Sequence[ScannedPage], slot_of: Mapping[PageId, int], slot: int, reference: Reference, with_template: bool) -> _SlotWork:
    """The pages of Grundseite ``slot``, sorted by what is to do with them."""
    members = [page for page in pages if slot_of.get((page.pdf, page.page)) == slot and not page.assumed]
    return _SlotWork(
        reference.raster, members, moving=[page for page in members if not page.fixed],
        fixed=[page for page in members if page.fixed][: tuning.FIXED_PAGES_MEASURED], median=not with_template and len(members) > 2,
    )
