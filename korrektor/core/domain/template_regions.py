"""Superseiten regions from the layout of the printed exam (Zuschnitt Schritt 1, "Bereiche aus Blattwerk"; pure).

The source measured where every (sub)task stands on the printed exam
(`print_layout.PrintLayout.regions`: code, template page, box in points). Once the
scans lie on that print (Auto-Justierung with the printed exam, scale included),
the same box on the same page of every person is the task's region - a
Superseiten region (``student_pdf == ""``). This module only plans; the one write
path (`upsert_regions_immediate`) checks and saves, as one undo step.

Rules:

- One region per layout region. A task across a page break has two layout regions
  and so two regions with the same code, which the region model allows.
- ``page_of`` maps template pages to exam pages (the caller knows how the scans
  were ordered). A layout region on a template page without exam page is not
  placed; its page is reported (`TemplateRegionPlan.unplaced_pages`).
- Only codes of the known task list (`catalog_tasks.planned_tasks`) are placed;
  others are reported (`unknown_codes`) - the write path would refuse them
  anyway, because it has no points for them.
- Existing Superseiten regions: a region on the same page holding exactly this
  one code *is* that region. "Fehlende ergänzen" (``replace_all=False``) leaves it
  as it is (`kept`); "Alle ersetzen" gives it the measured box and keeps its
  ``region_id``, so marks, symbols and corrections stay with it. Every other
  Superseiten region is then listed in `obsolete` for the caller to remove.
  Einzelseiten regions (Zuschnitt Schritt 2) are never touched.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from korrektor.core.domain.catalog_tasks import planned_tasks
from korrektor.core.domain.model_regions import RegionBox
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.print_layout import PrintLayout


@dataclass(frozen=True, slots=True)
class PlannedRegion:
    """One Superseiten region to save: exam page, box (points), its one code, the existing region it updates (``None``: new)."""

    page_number: int
    box: RegionBox
    code: str
    region_id: str | None = None


@dataclass(frozen=True, slots=True)
class TemplateRegionPlan:
    """What "Bereiche aus Blattwerk" would do (module docstring).

    Attributes:
        regions: Regions to create or update, in print order.
        kept: Layout regions that already have their region ("Fehlende ergänzen").
        obsolete: ``region_id`` of Superseiten regions that "Alle ersetzen" removes.
        unplaced_pages: Template pages with tasks but without exam page.
        unknown_codes: Layout codes the known task list does not have.
    """

    regions: tuple[PlannedRegion, ...]
    kept: int = 0
    obsolete: tuple[str, ...] = ()
    unplaced_pages: tuple[int, ...] = ()
    unknown_codes: tuple[str, ...] = ()

    @property
    def needs_a_look(self) -> bool:
        """True when something was left out - the one message after the run names it."""
        return bool(self.unplaced_pages or self.unknown_codes)


def template_regions(exam: ExamProject, layout: PrintLayout, page_of: Mapping[int, int], *, replace_all: bool) -> TemplateRegionPlan:
    """Plan the Superseiten regions of ``layout`` for ``exam`` (module docstring for the rules).

    Args:
        exam: The exam as it is (its regions and known task list).
        layout: The layout of the printed exam; only its regions are used.
        page_of: Template page -> exam page (1-based both).
        replace_all: ``False`` = "Fehlende ergänzen", ``True`` = "Alle ersetzen".

    Returns:
        The plan; nothing is changed.
    """
    known = {entry.code for entry in planned_tasks(exam)}
    existing = [region for region in exam.regions if not region.is_single_page]
    own = {(region.page_number, region.task_codes[0]): region for region in existing if len(region.task_codes) == 1}
    regions: list[PlannedRegion] = []
    unplaced: list[int] = []
    unknown: list[str] = []
    used: set[str] = set()
    kept = 0
    for measured in layout.regions:
        code = measured.code.strip().upper()
        if code not in known:
            unknown += [code] if code not in unknown else []
            continue
        page = page_of.get(measured.page)
        if page is None:
            unplaced += [measured.page] if measured.page not in unplaced else []
            continue
        present = own.get((page, code))
        if present is not None and present.region_id not in used:
            used.add(present.region_id)
            if not replace_all:
                kept += 1
                continue
        box = RegionBox(measured.box.x0, measured.box.y0, measured.box.x1, measured.box.y1)
        regions.append(PlannedRegion(page, box, code, present.region_id if present is not None else None))
    obsolete = tuple(region.region_id for region in existing if region.region_id not in used) if replace_all else ()
    return TemplateRegionPlan(tuple(regions), kept, obsolete, tuple(unplaced), tuple(unknown))
