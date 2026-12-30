"""Read the crosses in the printed check boxes of aligned scans ("Kreuze lesen", Schulpilot Stufe 2.12).

Per box (`box_state`) the scan is compared with the exam's copy of the empty print
(`template_copies.stored_template`) in the same rectangle: the box's character cell
from the layout (`checkbox_scoring.AnswerField.box`) plus a margin, read at
`tuning.CHECKBOX_SCALE`, darkest pen channel, the Korrektor's own marks left out.

* The box finds its printed border on the scan (`_find_print`): within
  `CHECKBOX_SEARCH_PT` of where the layout has it, the place where the most of the
  border lies on scan ink. Less than `CHECKBOX_FOUND_MIN` of it there means the page
  does not lie on the print (not aligned, another page, a crumpled sheet) and the box
  is `UNCLEAR` - never read from a place where it is not. The search takes up what an
  Auto-Justierung leaves (a scan off by 1-2 pt would make the border itself count as
  a cross).
* What the scan has beyond the print there (ink farther than
  `CHECKBOX_PRINT_TOLERANCE_PT` from any printed ink, so neighbouring labels and the
  border do not count), within `CHECKBOX_MARGIN_PT` of the border, as a share of the
  box's area, decides: empty, ticked, or unclear in between.
* A box whose inside is ink to `CHECKBOX_FILLED_MIN` or more is filled in and
  unclear: in many classes that means "corrected".

Scans are expected in the template's coordinates, which the Auto-Justierung "Mit
Blattwerk-Klausur" gives them (same as the regions from Blattwerk). Pages come from
the caller (`read_checkboxes`): PyMuPDF is used on the thread that runs the
generator, the work per box is small, so there are no threads here.

GRENZE(kreuze): only marks in or right at the box count; a crossed-out cross with a
new one beside it, or a written "nein", is not understood (filled boxes and
everything doubtful stay for the teacher).
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence

import fitz
import numpy as np

from korrektor.core.domain.checkbox_scoring import CHECKED, EMPTY, UNCLEAR, AnswerField, FieldKey
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.page_raster import rasterize_darkest

PageSource = Callable[[str, int], "fitz.Page | None"]
"""``(student_id, page of the printed exam) -> page of the scan``, ``None`` when the scan lacks it."""


def box_state(scan: np.ndarray, template: np.ndarray, cell: tuple[int, int, int, int], scale: float) -> str:
    """`CHECKED`, `EMPTY` or `UNCLEAR` for one box (rules in the module docstring).

    Args:
        scan: Darkest-channel crop of the scan around the box (cell plus margin).
        template: The same crop of the empty print.
        cell: ``(x0, y0, x1, y1)`` of the character cell within the crops, in pixels.
        scale: Pixels per point of the crops.
    """
    ink, printed = scan < tuning.CHECKBOX_DARK, template < tuning.CHECKBOX_DARK
    x0, y0, x1, y1 = cell
    border = np.zeros_like(printed)
    border[y0:y1, x0:x1] = printed[y0:y1, x0:x1]
    ys, xs = np.nonzero(border)
    if not len(ys):
        return UNCLEAR  # nothing printed in the cell: no box to look at
    found = _find_print(ink, border, round(tuning.CHECKBOX_SEARCH_PT * scale))
    if found is None:
        return UNCLEAR
    dy, dx = found
    printed = _shifted(printed, dy, dx)
    top, bottom, left, right = ys.min() + dy, ys.max() + 1 + dy, xs.min() + dx, xs.max() + 1 + dx
    tolerance = max(1, round(tuning.CHECKBOX_PRINT_TOLERANCE_PT * scale))
    inside = ink[top + 2 * tolerance : bottom - 2 * tolerance, left + 2 * tolerance : right - 2 * tolerance]
    if inside.size and inside.mean() >= tuning.CHECKBOX_FILLED_MIN:
        return UNCLEAR
    margin = round(tuning.CHECKBOX_MARGIN_PT * scale)
    extra = (ink & ~_grow(printed, tolerance))[max(0, top - margin) : bottom + margin, max(0, left - margin) : right + margin]
    share = extra.sum() / ((bottom - top) * (right - left))
    if share <= tuning.CHECKBOX_EMPTY_MAX:
        return EMPTY
    return CHECKED if share >= tuning.CHECKBOX_CHECKED_MIN else UNCLEAR


def read_boxes(scan: fitz.Page, template: fitz.Page, fields: Sequence[AnswerField]) -> dict[FieldKey, str]:
    """The state of every box in ``fields`` (all on this page of the print) on this page of the scan."""
    scale = tuning.CHECKBOX_SCALE
    margin = tuning.CHECKBOX_MARGIN_PT + tuning.CHECKBOX_PRINT_TOLERANCE_PT + tuning.CHECKBOX_SEARCH_PT
    states = {}
    for item in fields:
        box = item.box
        clip = fitz.Rect(box.x0 - margin, box.y0 - margin, box.x1 + margin, box.y1 + margin)
        scan_crop, template_crop = rasterize_darkest(scan, scale, clip), rasterize_darkest(template, scale, clip)
        height = min(scan_crop.shape[0], template_crop.shape[0])
        width = min(scan_crop.shape[1], template_crop.shape[1])
        inner = round(margin * scale)
        cell = (inner, inner, width - inner, height - inner)
        states[item.key] = box_state(scan_crop[:height, :width], template_crop[:height, :width], cell, scale)
    return states


def read_checkboxes(
    student_ids: Sequence[str], fields: Sequence[AnswerField], template: fitz.Document, scan_page: PageSource
) -> Generator[Progress, None, tuple[dict[str, dict[FieldKey, str]], dict[str, list[int]]]]:
    """Read every box for every person; yields progress page by page.

    Args:
        student_ids: The persons to read, in order.
        fields: Every box of the exam (`checkbox_scoring.answer_fields_of`).
        template: The exam's copy of the empty print.
        scan_page: Where a person's page of the print lies in their scan (`PageSource`).

    Returns:
        ``(states, missing)``: per person the state of every box on the pages they have, and per person the
        pages of the print with boxes their scan lacks (those boxes are absent from ``states``).
    """
    by_page: dict[int, list[AnswerField]] = {}
    for item in fields:
        by_page.setdefault(item.page, []).append(item)
    pages = sorted(by_page)
    total = len(student_ids) * len(pages)
    states: dict[str, dict[FieldKey, str]] = {}
    missing: dict[str, list[int]] = {}
    for done, (student_id, page) in enumerate(((s, p) for s in student_ids for p in pages), start=1):
        scan = scan_page(student_id, page)
        if scan is None:
            missing.setdefault(student_id, []).append(page)
        else:
            states.setdefault(student_id, {}).update(read_boxes(scan, template.load_page(page - 1), by_page[page]))
        yield Progress(done, total, "Kreuze lesen")
    return states, missing


def _find_print(ink: np.ndarray, border: np.ndarray, reach: int) -> tuple[int, int] | None:
    """Where the printed ``border`` lies on the scan's ``ink``: ``(dy, dx)`` within ``reach`` px, ``None`` if nowhere.

    Coarse in steps of two pixels, then the neighbours of the best place; the
    measure is the share of the border on scan ink (one pixel of give).
    """
    target, total = _grow(ink, 1), border.sum()

    def share(dy: int, dx: int) -> float:
        return float((_shifted(border, dy, dx) & target).sum()) / total

    candidates = [(dy, dx) for dy in range(-reach, reach + 1, 2) for dx in range(-reach, reach + 1, 2)]
    best = max(candidates, key=lambda place: (share(*place), -abs(place[0]) - abs(place[1])))
    best = max(((best[0] + dy, best[1] + dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)), key=lambda place: share(*place))
    return best if share(*best) >= tuning.CHECKBOX_FOUND_MIN else None


def _shifted(mask: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """``mask`` moved by ``dy`` rows and ``dx`` columns; what moves in is empty."""
    moved = np.zeros_like(mask)
    height, width = mask.shape
    moved[max(0, dy) : height + min(0, dy), max(0, dx) : width + min(0, dx)] = mask[max(0, -dy) : height - max(0, dy), max(0, -dx) : width - max(0, dx)]
    return moved


def _grow(mask: np.ndarray, radius: int) -> np.ndarray:
    """``mask`` widened by ``radius`` pixels in every direction (a square neighbourhood)."""
    padded = np.pad(mask, radius)
    grown = np.zeros_like(mask)
    height, width = mask.shape
    for dy in range(2 * radius + 1):
        for dx in range(2 * radius + 1):
            grown |= padded[dy : dy + height, dx : dx + width]
    return grown
