"""A complete scan from another scanner added to a partly corrected exam: Auto-Justierung with "Nur neue Seiten" and without."""

from __future__ import annotations

import random
from pathlib import Path

import fitz
import pytest

from korrektor.core.domain.page_geometry import PageTransform
from korrektor.core.domain.scan_page_order import MissingPage
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform
from tests.scan_fixtures import MM, image_pdf, other_scanner, render_gray, scan_image, scribble, template_pdf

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
