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
from korrektor.infrastructure.imaging.analysis_progress import Progress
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


def place_pages(
    pages: Sequence[ScannedPage], slot_of: Mapping[PageId, int], references: Sequence[Reference], *, with_template: bool
) -> Generator[Progress, None, dict[PageId, Placement]]:
    """``(scale, offset)`` of every page that is a Grundseite and not fixed (module docstring); yields after every measured page."""
    total = max(1, sum(not page.fixed for page in pages))
    done = 0
    placements: dict[PageId, Placement] = {}
    for slot, reference in enumerate(references):
        members = [page for page in pages if slot_of.get((page.pdf, page.page)) == slot]
        moving = [page for page in members if not page.fixed]
        fixed = [page for page in members if page.fixed][: tuning.FIXED_PAGES_MEASURED]
        if not moving:
            continue
        target = reference.raster
        if not with_template and len(members) > 2:
            target = yield from _median_target(members, target, Progress(done, total, "Ausrichten"))
        lies = []
        for page in fixed:
            lies.append(Lie.of_fixed(page, fit_scale(target, page, search=with_template)))
            page.drop_views(keep_chosen=False)
            yield Progress(done, total, "Ausrichten")
        for page in moving:
            measured = fit_scale(target, page, search=with_template) if with_template or lies else (1.0, shift_to(target, page))
            placements[(page.pdf, page.page)] = Lie.usual(lies).carry(page, measured) if lies else measured
            page.drop_views(keep_chosen=False)
            done += 1
            yield Progress(done, total, "Ausrichten")
    return placements


def _median_target(members: Sequence[ScannedPage], target: np.ndarray, progress: Progress) -> Generator[Progress, None, np.ndarray]:
    """What all pages of one Grundseite have in common, laid onto ``target``; repeats ``progress`` after every page."""
    first = []
    for page in members:
        first.append(shift_to(target, page))
        yield progress
    return common_part(members, first, target.shape)
