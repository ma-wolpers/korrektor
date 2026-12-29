"""Where a correction mark may lie: its region's box, or the whole page for a Seitenmarke (pure, no GUI).

One answer for every caller that has to decide whether a mark is "inside":
the PDF write-back burns only marks inside their bounds, and copying a
mark stores its position relative to them. Before Seitenmarken existed this
lived in the GUI (`_resolve_annotation_clip_box`) and knew only regions - a
grade placed outside its region was silently never exported.

- Seitenmarke (``page_level``, Korrektur-Schritt 2): the page box the caller
  passes (the PDF page's rectangle, or the full-page preview segment).
- Region mark: the box of the region ``region_id`` names, if that region is on
  the mark's page; otherwise ``None`` (the region moved or was removed).
- Legacy mark without ``region_id``: the box of the first region on its page
  that contains it (the schema migration resolves unique cases on load).
"""

from __future__ import annotations

from typing import Mapping, NamedTuple, Protocol

from korrektor.core.domain.models import ExamProject, PdfAnnotation

Box = tuple[float, float, float, float]


class RegionBox(Protocol):
    """What `mark_bounds` needs of a region template: its page and box."""

    page_number: int
    box: Box


class RegionArea(NamedTuple):
    """The plainest `RegionBox`: where one region lies."""

    page_number: int
    box: Box


def region_areas(exam: ExamProject) -> dict[str, RegionArea]:
    """Page and box of every region of ``exam`` by ``region_id``."""
    return {
        region.region_id: RegionArea(region.page_number, (region.box.x0, region.box.y0, region.box.x1, region.box.y1))
        for region in exam.regions
    }


def point_in_box(x: float, y: float, box: Box) -> bool:
    """True if ``(x, y)`` lies inside ``box`` (edges included)."""
    x0, y0, x1, y1 = box
    return x0 <= x <= x1 and y0 <= y <= y1


def box_around(x: float, y: float, size: tuple[float, float]) -> Box:
    """The box of ``size`` (width, height) with its centre at ``(x, y)`` - where a mark lies, whose anchor is its centre."""
    width, height = size
    return x - width / 2.0, y - height / 2.0, x + width / 2.0, y + height / 2.0


def boxes_touch(first: Box, second: Box) -> bool:
    """True if the boxes share at least one point (edges included)."""
    return first[0] <= second[2] and second[0] <= first[2] and first[1] <= second[3] and second[1] <= first[3]


def mark_bounds(annotation: PdfAnnotation, templates: Mapping[str, RegionBox], page_box: Box | None) -> Box | None:
    """Bounds of ``annotation`` (see module docstring), or ``None`` if it has none.

    Args:
        annotation: The mark.
        templates: Region templates by ``region_id`` (only page and box are read).
        page_box: The page rectangle in PDF points; required for a Seitenmarke,
            ignored for region marks. ``None`` makes a Seitenmarke boundless (``None``).
    """
    if annotation.page_level:
        return page_box
    if annotation.region_id:
        template = templates.get(annotation.region_id)
        if template is None or template.page_number != annotation.page_number:
            return None
        return template.box
    for template in templates.values():
        if template.page_number == annotation.page_number and point_in_box(annotation.x, annotation.y, template.box):
            return template.box
    return None


def mark_is_inside(annotation: PdfAnnotation, templates: Mapping[str, RegionBox], page_box: Box | None) -> bool:
    """True if ``annotation`` has bounds and its anchor lies within them (what the PDF export burns in)."""
    bounds = mark_bounds(annotation, templates, page_box)
    return bounds is not None and point_in_box(annotation.x, annotation.y, bounds)


def stranded_marks(before: ExamProject, after: ExamProject) -> list[PdfAnnotation]:
    """Marks that lay inside their region in ``before`` and no longer do in ``after`` (a region was moved or redrawn).

    Marks keep their place on the page when a region moves. These would then
    be missing in the PDF, so the user is asked first. Marks that were outside
    already, Seitenmarken and marks ``after`` no longer has are not reported.
    """
    old_areas, new_areas = region_areas(before), region_areas(after)
    inside = {mark.annotation_id for mark in before.pdf_annotations if mark_is_inside(mark, old_areas, None)}
    return [mark for mark in after.pdf_annotations if mark.annotation_id in inside and not mark_is_inside(mark, new_areas, None)]
