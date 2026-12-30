"""The printed exam as Grundseiten, and whether a person's page lies on it (Auto-Justierung, Zuschnitt Schritt 1).

`template_pages` is the one rule which pages of the printed exam are Grundseiten:
every page except white ones, in print order. White scans are deleted, so a
white template page (an empty back side) would be reported as missing for
everyone. The Auto-Justierung with template sorts every scan in this order and
fills gaps, so exam place ``k`` is the ``k``-th Grundseite (`places_of`).

`check_on_print` measures, after the Auto-Justierung was applied, whether the
pages really lie on the print: same page (`registration.similarity`), straight
(deskew angle), not shifted (`scan_pages.shift_to`) and not scaled
(`print_scale.residual_scale`), each within `tuning.ON_PRINT_*`. That is what
"Bereiche aus Blattwerk" needs before it puts the measured boxes onto every
person; it never trusts a remembered "was aligned" that a later scan or edit
could have made untrue.
"""

from __future__ import annotations

from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from korrektor.core.domain.models import StudentExam
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.page_content import is_blank
from korrektor.infrastructure.imaging.page_raster import fit_to_shape, rasterize_page
from korrektor.infrastructure.imaging.print_scale import residual_scale
from korrektor.infrastructure.imaging.registration import signature, similarity
from korrektor.infrastructure.imaging.scan_pages import SCALE, ScannedPage, read_page, shift_to
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly

_PHASE = "Lage prüfen"


@dataclass(frozen=True)
class TemplatePage:
    """One Grundseite of the printed exam: its page number there, analysis raster (`scan_pages.SCALE`), landscape?"""

    number: int
    raster: np.ndarray
    landscape: bool


def template_pages(template: Path) -> list[TemplatePage]:
    """The Grundseiten of the printed exam ``template``: every page except white ones, in print order."""
    document = open_pdf(template)
    try:
        pages = []
        for number in range(1, document.page_count + 1):
            rect = document.load_page(number - 1).rect
            raster = rasterize_page(document, number, SCALE)
            if not is_blank(raster):
                pages.append(TemplatePage(number, raster, rect.width > rect.height))
        return pages
    finally:
        close_quietly(document)


def places_of(pages: Sequence[TemplatePage]) -> dict[int, int]:
    """Template page number -> exam place after an Auto-Justierung with this template (the ``k``-th Grundseite is place ``k``)."""
    return {page.number: place for place, page in enumerate(pages, start=1)}


@dataclass(frozen=True)
class OnPrintReport:
    """Result of `check_on_print`.

    Attributes:
        on_print: Persons (PDF file name) whose checked pages all lie on the print.
        off: Per person the exam places that do not (or that the PDF lacks).
    """

    on_print: tuple[str, ...]
    off: Mapping[str, tuple[int, ...]] = field(default_factory=dict)


def check_on_print(
    students: Sequence[tuple[StudentExam, Path]], pages: Sequence[TemplatePage], places: Sequence[int]
) -> Generator[Progress, None, OnPrintReport]:
    """Check exam ``places`` of every person against the Grundseiten ``pages`` (module docstring); one step per page.

    Args:
        students: Each person with the path of their PDF.
        pages: `template_pages` of the printed exam.
        places: Exam places to check (the ones the layout puts regions on).
            A place missing in a person's scan is skipped: nothing lies there.

    Returns:
        The report; nothing is changed.
    """
    by_place = {place: page for place, page in enumerate(pages, start=1)}
    wanted = [place for place in places if place in by_place]
    total, done = max(1, len(students) * len(wanted)), 0
    on_print: list[str] = []
    off: dict[str, tuple[int, ...]] = {}
    for student, path in students:
        document = open_pdf(path)
        wrong: list[int] = []
        try:
            for place in wanted:
                if student.has_page(place):
                    pdf_page = student.pdf_page(place)
                    if pdf_page > document.page_count or not lies_on_print(by_place[place].raster, read_page(document, student.pdf_filename, pdf_page)):
                        wrong.append(place)
                done += 1
                yield Progress(done, total, _PHASE)
        finally:
            close_quietly(document)
        if wrong:
            off[student.pdf_filename] = tuple(wrong)
        else:
            on_print.append(student.pdf_filename)
    return OnPrintReport(tuple(on_print), off)


def lies_on_print(reference: np.ndarray, scanned: ScannedPage) -> bool:
    """Whether the (edited) page ``scanned`` lies on the template page ``reference`` within `tuning.ON_PRINT_*`."""
    if scanned.blank or abs(scanned.skew) > tuning.ON_PRINT_MAX_SKEW_DEG:
        return False
    view = fit_to_shape(scanned.raster, reference.shape)
    if similarity(signature(reference), signature(view)) < tuning.MATCH_CONFIDENT_SCORE:
        return False
    shift_x, shift_y = shift_to(reference, scanned)
    if max(abs(shift_x), abs(shift_y)) > tuning.ON_PRINT_MAX_SHIFT_PT:
        return False
    residual = residual_scale(reference, scanned)
    return residual is None or abs(residual) <= tuning.ON_PRINT_MAX_SCALE
