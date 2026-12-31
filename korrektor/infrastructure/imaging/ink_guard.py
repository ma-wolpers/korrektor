"""Auto-Justierung: an edit never pushes writing or print off the page.

The written page keeps its size, so whatever an edit moves over the edge is cut
off (`PageTransform`). A page may be measured against the wrong print, or the
person wrote up to the edge: `keep_ink` checks the finished edit against the ink that is
really there and takes back as much as needed. What may leave the page is
paper: white, ruled or squared lines (they run through the whole sheet,
`page_content.ink_off_lines`) and shadows the scanner left along the edge.

GRENZE: specks smaller than `tuning.INK_GUARD_MIN_PX` count as dust, otherwise a
grain of scanner noise at the edge would hold every page; a single dot there can
be lost.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np

from korrektor.core.domain.page_geometry import PageTransform, quarter_turns
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.components import find_components
from korrektor.infrastructure.imaging.page_content import ink_off_lines
from korrektor.infrastructure.imaging.page_raster import WHITE, transform_raster
from korrektor.infrastructure.imaging.scan_pages import SCALE, ScannedPage
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform

InkBox = tuple[float, float, float, float]
"""``(left, top, right, bottom)`` of the ink in points from the page center, after the rotation, before scale and shift."""


def keep_ink(scanned: ScannedPage, edit: PageEdit) -> PageEdit:
    """``edit``, changed as little as needed so that all ink of the page stays on it; the same object if nothing would be lost.

    In this order: a smaller shift; no enlargement; no fine rotation (only the
    quarter turn). The last step always works, because the page then lies on the
    sheet as it was scanned.
    """
    if edit.deleted or not edit.changes_geometry:
        return edit
    quarter = 90.0 * quarter_turns(edit.rotation_deg)
    straight = quarter - 360.0 if quarter > 180.0 else quarter
    for candidate in (edit, replace(edit, scale=min(edit.scale, 1.0)), replace(edit, scale=min(edit.scale, 1.0), rotation_deg=straight)):
        box = ink_box(scanned, candidate.rotation_deg)
        if box is None:
            return edit
        kept = _shift_within(candidate, box, edit_transform(scanned.width, scanned.height, candidate).target_size)
        if kept is not None:
            return kept
    return PageEdit(rotation_deg=straight)


def _shift_within(edit: PageEdit, box: InkBox, size: tuple[float, float]) -> PageEdit | None:
    """``edit`` with its shift moved to the nearest one that keeps ``box`` on a page of ``size``; ``None`` if there is none."""
    offsets = []
    for offset, low, high, length in ((edit.offset_x_pt, box[0], box[2], size[0]), (edit.offset_y_pt, box[1], box[3], size[1])):
        smallest, largest = -length / 2 - low * edit.scale, length / 2 - high * edit.scale
        if smallest > largest:
            return None
        offsets.append(min(max(offset, smallest), largest))
    if offsets == [edit.offset_x_pt, edit.offset_y_pt]:
        return edit
    # Rounded towards zero, so that rounding never pushes ink over the edge again.
    x, y = (float(np.trunc(offset * 100) / 100) for offset in offsets)
    return replace(edit, offset_x_pt=x, offset_y_pt=y)


def ink_box(scanned: ScannedPage, rotation_deg: float) -> InkBox | None:
    """Where the page's ink lies once it is turned by ``rotation_deg``; ``None`` for a page without ink.

    The page is turned on a larger sheet of its own paper, so that nothing is cut
    off while measuring and the edge of the paper is no line.
    """
    paper = _without_edge_shadows(scanned.raster)
    border = int(max(paper.shape) * tuning.INK_GUARD_BORDER)
    sheet = np.pad(paper, border, constant_values=WHITE)
    height, width = (side / SCALE for side in sheet.shape)
    turned = transform_raster(sheet, PageTransform(width, height, rotation_deg), SCALE)
    areas = find_components(ink_off_lines(turned, tuning.GRID_WRITING_CONTRAST))
    areas = areas.select(areas.area >= tuning.INK_GUARD_MIN_PX)
    if not areas.area.size:
        return None
    center_y, center_x = turned.shape[0] / 2, turned.shape[1] / 2
    return (
        float(areas.left.min() - center_x) / SCALE,
        float(areas.top.min() - center_y) / SCALE,
        float(areas.right.max() - center_x) / SCALE,
        float(areas.bottom.max() - center_y) / SCALE,
    )


def _without_edge_shadows(raster: np.ndarray) -> np.ndarray:
    """The raster on white paper, without the shadows a scanner leaves where the sheet ends (`tuning.MARGIN_FRACTION` wide at most).

    First whole rows and columns that are dark from the edge on, then single dark
    areas that touch the edge and stay within its strip. GRENZE: a mark written
    into that strip and over the edge looks the same and is not protected.
    """
    page = np.clip(raster.astype(np.int16) + (WHITE - int(np.percentile(raster, 90))), 0, WHITE).astype(np.uint8)
    dark = WHITE - tuning.GRID_WRITING_CONTRAST
    height, width = page.shape
    strip_y, strip_x = int(height * tuning.MARGIN_FRACTION), int(width * tuning.MARGIN_FRACTION)
    for side, strip in ((page, strip_y), (page[::-1], strip_y), (page.T, strip_x), (page.T[::-1], strip_x)):
        for line in side[:strip]:
            if np.median(line) >= dark:
                break
            line[:] = WHITE
    areas = find_components(page < dark)
    in_strip = (
        ((areas.top == 0) & (areas.bottom <= strip_y))
        | ((areas.bottom == height) & (areas.top >= height - strip_y))
        | ((areas.left == 0) & (areas.right <= strip_x))
        | ((areas.right == width) & (areas.left >= width - strip_x))
    )
    shadows = areas.select(in_strip)
    for left, top, right, bottom in zip(shadows.left, shadows.top, shadows.right, shadows.bottom):
        page[top:bottom, left:right] = WHITE
    return page
