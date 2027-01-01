"""A complete scan from another scanner added to a partly corrected exam: Auto-Justierung with "Nur neue Seiten" and without."""

from __future__ import annotations

import random
from pathlib import Path

import fitz
import pytest

from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition
from korrektor.core.domain.page_geometry import PageTransform
from korrektor.core.domain.page_origin import bound_places, marked_places, new_places, pdf_pages
from korrektor.core.domain.page_remap import PdfPagePlan, remap_exam
from korrektor.core.domain.scan_page_order import MissingPage
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform
from tests.scan_fixtures import MM, grid_image, image_pdf, other_scanner, render_gray, scan_image, scribble, template_pdf, write_lines

_PAGES = 4
_OLD_SHIFT = (3.0, 2.0)
"""Where the old pages lie beside the template (mm): they were once adjusted to each other, not to it."""

_OLD = {"a.pdf": (1, 2), "b.pdf": (1, 3), "c.pdf": (1, 2, 3)}
"""Pages of the first scan; page 4 is missing for everyone."""
_GAPS = {"b.pdf": (1, MissingPage(2), 2)}
"""Saved order of the old pages, where a gap was entered before the Nachscan."""


def _new_shift(person: int, page: int) -> tuple[float, tuple[float, float]]:
    """Tilt (degrees) and shift (mm) of a page in the new scan."""
    rng = random.Random(100 * person + page)
    return rng.uniform(-1.2, 1.2), (rng.uniform(-3, 3), rng.uniform(-3, 3))


@pytest.fixture(scope="module")
def scans(tmp_path_factory) -> tuple[Path, list[ScanSource]]:
    """Old pages straight at `_OLD_SHIFT`, behind them every page of the exam from the other scanner; the handwriting is the same."""
    folder = tmp_path_factory.mktemp("nachscan")
    template = template_pdf(folder / "vorlage.pdf", pages=_PAGES)
    sources = []
    with fitz.open(template) as document:
        for person, (pdf, old) in enumerate(_OLD.items()):
            sheets = {page: scribble(render_gray(document, page), seed=10 * person + page) for page in range(1, _PAGES + 1)}
            images = [scan_image(sheets[page], shift_mm=_OLD_SHIFT) for page in old]
            for page, sheet in sheets.items():
                tilt, shift = _new_shift(person, page)
                images.append(scan_image(other_scanner(sheet), tilt_deg=tilt, shift_mm=shift))
            new = range(len(old) + 1, len(images) + 1)
            saved = _GAPS.get(pdf, tuple(range(1, len(old) + 1)))
            sources.append(ScanSource(pdf, image_pdf(folder / pdf, images), new_pages=frozenset(new), order=(*saved, *new)))
    return template, sources


def _run(sources: list[ScanSource], template: Path | None, only_new: bool) -> AutoResult:
    generator = run_auto_adjust(sources, template=template, only_new=only_new)
    last = 0
    try:
        while True:
            progress = next(generator)
            assert last <= progress.done <= progress.total
            last = progress.done
    except StopIteration as stop:
        return stop.value


def _lands(pdf: str, page: int, edit: PageEdit, point: tuple[float, float]) -> tuple[float, float]:
    """Where a ``point`` of template ``page`` lies after ``edit`` of the new scan (the scanner's steps, then the edit)."""
    width, height = 595.44, 841.68  # 827 × 1169 px at 100 dpi
    tilt, shift = _new_shift(list(_OLD).index(pdf), page)
    x, y = (center + 1.01 * (value - center) + moved * MM for value, center, moved in zip(point, (width / 2, height / 2), shift))
    return edit_transform(width, height, edit).map_point(*PageTransform(width, height, -tilt).map_point(x, y))


@pytest.mark.parametrize("with_template", [True, False], ids=["vorlage", "ohne-vorlage"])
def test_only_new_pages_are_moved_and_they_lie_where_the_old_ones_lie(scans, with_template):
    template, sources = scans
    result = _run(sources, template if with_template else None, only_new=True)
    assert result.slot_count == _PAGES
    # In the PDFs: a = 1 2 | 1 2 3 4, b = 1 3 | 1 2 3 4, c = 1 2 3 | 1 2 3 4
    a, b, c = (result.plans[pdf] for pdf in _OLD)
    assert (a.order, b.order, c.order) == ([1, 2, 5, 6, 3, 4], [1, 4, 2, 6, 3, 5], [1, 2, 3, 7, 4, 5, 6])
    assert (a.copy_of, b.copy_of, c.copy_of) == ({3: 1, 4: 2}, {3: 1, 5: 2}, {4: 1, 5: 2, 6: 3})
    for pdf, old in _OLD.items():
        plan = result.plans[pdf]
        assert not set(range(1, len(old) + 1)) & set(plan.edits), pdf
        assert {page for page, edit in plan.edits.items() if edit.deleted} == set(plan.copy_of)
        assert plan.missing_slots == [] and plan.notes == {}
    for pdf, plan, original, page in (("a.pdf", a, 5, 3), ("b.pdf", b, 4, 2)):
        for point in ((80.0, 120.0), (500.0, 700.0)):
            expected = [value + moved * MM for value, moved in zip(point, _OLD_SHIFT)]
            assert _lands(pdf, page, plan.edits[original], point) == pytest.approx(expected, abs=0.8 * MM), (pdf, page)
    if with_template:  # nobody has an old page 4: it goes onto the template itself
        assert _lands("a.pdf", 4, a.edits[6], (300.0, 400.0)) == pytest.approx((300.0, 400.0), abs=0.8 * MM)


def test_without_the_switch_all_pages_are_adjusted_but_the_old_one_stays_the_grundseite(scans):
    template, sources = scans
    result = _run(sources, template, only_new=False)
    a, b = result.plans["a.pdf"], result.plans["b.pdf"]
    assert result.slot_count == _PAGES and a.order == [1, 2, 5, 6, 3, 4] and b.order == [1, 4, 2, 6, 3, 5]
    assert a.copy_of == {3: 1, 4: 2} and a.notes == {}
    assert a.edits[1].offset_x_pt == pytest.approx(-_OLD_SHIFT[0] * MM, abs=0.6 * MM)


def test_an_old_extra_sheet_between_goes_behind_with_its_own_bereich_and_mark(tmp_path):
    """Anna: page 1, an extra sheet with a Bereich and a mark of its own, page 2; page 3 comes with the Nachscan. Nothing is lost."""
    template = template_pdf(tmp_path / "vorlage.pdf", pages=3)
    with fitz.open(template) as document:
        printed = [scribble(render_gray(document, page), seed=page) for page in (1, 2, 3)]
    sheet = write_lines(grid_image(written=False), seed=7, lines=12)
    path = image_pdf(tmp_path / "a.pdf", [printed[0], sheet, printed[1], other_scanner(printed[2])])
    student = StudentExam("a", "Anna", "a.pdf", 4, added_pages=(4,))
    own = RegionAssignment("own", "a.pdf", 2, RegionBox(50.0, 50.0, 300.0, 300.0), ["1A"], ["A"])
    mark = PdfAnnotation("m", "a.pdf", 2, "symbol", "✓", "#ff0000", 100.0, 200.0, task_code="1A", region_id="own")
    exam = ExamProject("e", "Mathe", str(tmp_path), "", "", 4, students=[student], regions=[own], tasks=[TaskDefinition("1A", "1A", 2.0)], pdf_annotations=[mark])
    source = ScanSource(
        "a.pdf", path, new_pages=pdf_pages(student, new_places(exam, student)), marked_pages=pdf_pages(student, marked_places(exam, student)),
        bound_pages=pdf_pages(student, bound_places(exam, student)), order=(1, 2, 3, 4),
    )
    plan = _run([source], template, only_new=True).plans["a.pdf"]
    assert plan.order == [1, 3, 4, 2] and not {1, 2, 3} & set(plan.edits)
    places = {page: place for place, page in enumerate(plan.order, start=1)}
    after = remap_exam(exam, {"a.pdf": PdfPagePlan(places, {page: PageTransform(595.0, 842.0, 0.0) for page in places}, 4)})
    assert after.dropped == () and after.exam.regions[0].page_number == 4
    assert [(item.page_number, item.x, item.y, item.region_id) for item in after.exam.pdf_annotations] == [(4, 100.0, 200.0, "own")]


def test_only_marks_in_shared_bereiche_bind_a_page_to_its_place():
    student = StudentExam("a", "Anna", "a.pdf", 4)
    regions = [RegionAssignment("all", "", 2, RegionBox(0, 0, 9, 9), ["1A"], ["A"]), RegionAssignment("own", "a.pdf", 3, RegionBox(0, 0, 9, 9), ["1A"], ["B"])]

    def mark(place: int, region_id: str, page_level: bool = False) -> PdfAnnotation:
        return PdfAnnotation(f"m{place}", "a.pdf", place, "symbol", "✓", "#ff0000", 1.0, 1.0, region_id=region_id, page_level=page_level)

    marks = [mark(1, "", page_level=True), mark(2, "all"), mark(3, "own"), mark(4, "")]
    exam = ExamProject("e", "Mathe", "x", "", "", 4, students=[student], regions=regions, pdf_annotations=marks)
    assert bound_places(exam, student) == {2, 4} and marked_places(exam, student) == {1, 2, 3, 4}
