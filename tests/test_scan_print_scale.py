"""Printer scale in the Auto-Justierung with the printed exam (synthetic scans only): geometry, measuring, plan, texts."""

from pathlib import Path

import fitz
import pytest

from korrektor.adapters.gui.main_window_scan_workshop_auto import scan_auto_summary
from korrektor.adapters.gui.scan_workshop_texts import page_row, scale_text
from korrektor.core.domain.page_geometry import PageTransform
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform
from tests.scan_fixtures import MM, image_pdf, render_gray, scan_image, scribble, shrunk_print, template_pdf

_PRINTED = 0.96
"""Scale of the shrunk print: inside the measured range of real printers (spike 2.8: 0.94-0.97)."""

# person -> pages: (template page, printer scale, tilt°, shift mm)
_SCANS = {
    "klein.pdf": [(1, _PRINTED, 0.0, (2.0, -1.5)), (2, _PRINTED, 0.8, (-3.0, 2.0)), (3, _PRINTED, -0.5, (1.0, 1.0))],
    "voll.pdf": [(1, 1.0, 0.4, (1.0, 0.0)), (2, 1.0, 0.0, (0.0, 2.0)), (3, 1.0, 0.0, (0.0, 0.0))],
}


def test_the_scale_keeps_the_center_and_stretches_everything_around_it():
    transform = PageTransform(100.0, 200.0, 0.0, 0.0, 0.0, 1.1)
    assert transform.map_point(50.0, 100.0) == pytest.approx((50.0, 100.0))
    assert transform.map_point(0.0, 0.0) == pytest.approx((-5.0, -10.0))
    assert transform.bounding_box_of_rotated_source() == pytest.approx((-5.0, -10.0, 105.0, 210.0))
    turned = PageTransform(100.0, 200.0, 90.0, 3.0, -4.0, 1.1)
    assert turned.target_size == (200.0, 100.0)  # the page keeps its size, only the content grows
    assert turned.map_point(50.0, 0.0) == pytest.approx((100.0 + 110.0 + 3.0, 50.0 - 4.0))


def test_an_only_scaled_page_counts_as_changed_and_shows_its_size():
    edit = PageEdit(scale=1.0417)
    assert edit.is_scaled and edit.changes_geometry and not PageEdit().changes_geometry
    assert scale_text(edit) == "Größe 104 %" and scale_text(PageEdit()) == ""
    assert page_row(1, 1, edit, 1, "")[-1] == "geändert · Größe 104 %"


@pytest.fixture(scope="module")
def scans(tmp_path_factory) -> tuple[Path, dict[str, Path]]:
    folder = tmp_path_factory.mktemp("scale")
    template = template_pdf(folder / "vorlage.pdf", pages=3)
    document = fitz.open(template)
    paths = {}
    for seed, (pdf, pages) in enumerate(_SCANS.items()):
        images = []
        for index, (number, printed, tilt, shift) in enumerate(pages):
            page = scribble(render_gray(document, number), seed=seed * 10 + index)
            images.append(scan_image(shrunk_print(page, printed), tilt_deg=tilt, shift_mm=shift))
        paths[pdf] = image_pdf(folder / pdf, images)
    document.close()
    return template, paths


def _run(paths: dict[str, Path], template: Path | None) -> AutoResult:
    generator = run_auto_adjust([ScanSource(*item) for item in paths.items()], template=template)
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


def test_with_the_printed_exam_a_shrunk_print_is_brought_back_to_its_size(scans):
    """Scale within ±0.4 %, and a point of the printed exam lands back on itself within 1 pt (a writing line is 15-20 pt)."""
    template, paths = scans
    result = _run(paths, template)
    small, full = result.plans["klein.pdf"], result.plans["voll.pdf"]
    for original in (1, 2, 3):
        assert small.edits[original].scale == pytest.approx(1.0 / _PRINTED, abs=0.004), original
        assert full.edits.get(original, PageEdit()).scale == 1.0, original
    assert len(result.scales) == 3

    # Page 1 of "klein" (no tilt): a template point P is printed at C + s·(P - C), then shifted by the scanner.
    edit = small.edits[1]
    rect = fitz.open(paths["klein.pdf"]).load_page(0).rect
    width, height = rect.width, rect.height
    centre_x, centre_y = width / 2, height / 2
    for x, y in ((80.0, 120.0), (500.0, 700.0), (300.0, 420.0)):
        scanned = (centre_x + _PRINTED * (x - centre_x) + 2.0 * MM, centre_y + _PRINTED * (y - centre_y) - 1.5 * MM)
        assert edit_transform(width, height, edit).map_point(*scanned) == pytest.approx((x, y), abs=1.0)

    summary = scan_auto_summary(result, {}, 0)
    assert "3 Seite(n) waren mit 96 % Größe gedruckt" in summary


def test_without_template_nothing_says_which_size_is_right(scans):
    """GRENZE: against the other scans a shrunk print stays shrunk - never a guessed scale."""
    _template, paths = scans
    result = _run(paths, None)
    assert result.scales == []
    assert all(edit.scale == 1.0 for plan in result.plans.values() for edit in plan.edits.values())
