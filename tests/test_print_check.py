"""Assignment to a template page needs its print on the scan: handwriting never takes the place of a Grundseite."""

from pathlib import Path

import fitz
import numpy as np
import pytest

from korrektor.core.domain.scan_page_order import NOTE_UNMATCHED, MatchThresholds, MissingPage, PageFinding, assign_slots
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_raster import rasterize_page
from korrektor.infrastructure.imaging.print_check import print_pattern, print_presence, scan_ink
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from korrektor.infrastructure.imaging.scan_pages import SCALE, Reference
from tests.scan_fixtures import grid_image, image_pdf, render_gray, scan_image, template_pdf, write_lines

_LIMITS = MatchThresholds(0.35, 0.5, 0.08)


def _run(paths: dict[str, Path], template: Path) -> AutoResult:
    """Run the analysis to its end and return the result."""
    generator = run_auto_adjust([ScanSource(*item) for item in paths.items()], template=template)
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


@pytest.fixture(scope="module")
def template(tmp_path_factory) -> Path:
    return template_pdf(tmp_path_factory.mktemp("print") / "vorlage.pdf", pages=4)


def _raster(tmp_path: Path, image) -> np.ndarray:
    """Analysis raster of one image, read like a scanned page."""
    document = fitz.open(image_pdf(tmp_path / "seite.pdf", [image]))
    return rasterize_page(document, 1, SCALE)


def test_a_grundseite_without_its_print_is_never_assigned_however_similar_it_looks():
    finding = PageFinding(1, scores=(0.7, 0.2), printed=(False, False))
    assert assign_slots([finding], _LIMITS).slot_of == {}


def test_proven_print_assigns_a_page_whose_scores_are_low_and_close():
    """Heavy writing lowers all similarities; without the proof such a page was left over."""
    scores = (0.42, 0.45)
    assert assign_slots([PageFinding(1, scores=scores)], _LIMITS).slot_of == {}
    assert assign_slots([PageFinding(1, scores=scores, printed=(True, False))], _LIMITS).slot_of == {1: 0}


@pytest.mark.parametrize("page", [1, 2, 3, 4])
def test_print_is_found_under_handwriting_and_not_in_mere_handwriting(template, tmp_path, page):
    document = fitz.open(template)
    pattern = print_pattern(Reference(rasterize_page(document, page, SCALE), False))
    printed = render_gray(document, page)
    filled = scan_image(write_lines(printed, seed=page), shift_mm=(4, -3))
    foreign = write_lines(grid_image(written=False), seed=page, lines=24)
    assert print_presence(pattern, scan_ink(_raster(tmp_path, filled), pattern.shape)) > tuning.PRINT_MIN_PRESENCE + 0.1
    assert print_presence(pattern, scan_ink(_raster(tmp_path, foreign), pattern.shape)) < tuning.PRINT_MIN_PRESENCE - 0.1


def test_with_template_a_written_sheet_stays_without_grundseite_and_the_missing_page_is_reported(template, tmp_path):
    document = fitz.open(template)
    filled = [scan_image(write_lines(render_gray(document, page), seed=page, lines=12, top=0.4), upside_down=page == 3) for page in (1, 3, 4)]
    sheet = write_lines(grid_image(written=False), seed=7, lines=20)
    plan = _run({"a.pdf": image_pdf(tmp_path / "a.pdf", [*filled, sheet])}, template).plans["a.pdf"]
    assert plan.order == [1, MissingPage(2), 2, 3, 4]
    assert plan.slot_of == {1: 1, MissingPage(2): 2, 2: 3, 3: 4}
    assert plan.notes[4] == NOTE_UNMATCHED
    assert abs(plan.edits[2].rotation_deg) == pytest.approx(180, abs=0.3)
