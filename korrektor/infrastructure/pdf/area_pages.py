"""Draw the Bereiche of one person as the pages of a new PDF (`exam_anonymization`).

Each page is one picture of what the old page shows inside the Bereich, so
neither a text layer nor anything around or underneath it gets into the new
file. Covered areas are painted white in the picture itself, before it is
compressed. Korrektor's own marks are left out - they are data and are written
into the new PDF afterwards (`mark_writeback`) - while annotations of other
programs (pen, notes) become part of the picture.
"""

from __future__ import annotations

from pathlib import Path

import fitz

from korrektor.core.domain.exam_anonymization import AnonymousPerson, AreaPage
from korrektor.infrastructure.pdf.mark_stamps import remove_marker_stamps
from korrektor.infrastructure.pdf.pdf_io import open_pdf, save_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly
from korrektor.infrastructure.pdf.student_page import student_page

RENDER_ZOOM = 200 / 72
"""200 dpi: handwriting stays readable, a page stays far below 1 MB."""
_JPEG_QUALITY = 85
_WHITE = (255, 255, 255)


def write_area_pdf(source_path: Path, pair: AnonymousPerson, target_path: Path) -> None:
    """Write the new PDF of one person; without any Bereich it is a single blank page.

    Raises:
        FileServiceError: the source cannot be read or the target not written.
        ValueError: a page is missing in the source although the exam knows it (text for the user).
    """
    source, target = open_pdf(source_path), fitz.open()
    try:
        for area in pair.pages:
            _append_area(target, student_page(source, pair.source, area.source_page), area)
        if not pair.pages:
            target.new_page()
        save_pdf(target, target_path, garbage=4, deflate=True)
    finally:
        close_quietly(target)
        close_quietly(source)


def _append_area(target: fitz.Document, page: fitz.Page, area: AreaPage) -> None:
    """Append the picture of ``area`` on ``page``; what lies outside the page stays white."""
    remove_marker_stamps(page)
    zoom = fitz.Matrix(RENDER_ZOOM, RENDER_ZOOM)
    box = fitz.Rect(area.box.x0, area.box.y0, area.box.x1, area.box.y1)
    picture = fitz.Pixmap(fitz.csRGB, (box * zoom).irect, False)
    picture.clear_with(255)
    visible = box & page.rect
    if not visible.is_empty:
        drawn = page.get_pixmap(matrix=zoom, colorspace=fitz.csRGB, clip=visible, alpha=False)
        picture.copy(drawn, drawn.irect)
    for cover in area.covers:
        white = fitz.Rect(cover.x0, cover.y0, cover.x1, cover.y1) + (box.x0, box.y0, box.x0, box.y0)
        picture.set_rect((white * zoom).irect & picture.irect, _WHITE)
    width, height = area.size
    new_page = target.new_page(width=width, height=height)
    new_page.insert_image(new_page.rect, stream=picture.tobytes("jpeg", jpg_quality=_JPEG_QUALITY), keep_proportion=False)
