"""Auto-Justierung end to end on synthetic scans: order, rotation, shift, deletion and review notes."""

from pathlib import Path

import fitz
import pytest

from korrektor.core.domain.scan_page_order import NOTE_BLANK, NOTE_GRID, NOTE_UNMATCHED, MissingPage
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from tests.scan_fixtures import blank_image, grid_image, image_pdf, render_gray, scan_image, scribble, template_pdf

_MM = 72.0 / 25.4

# person -> scanned pages: (template page | "blank" | "grid" | "gridw", tilt°, shift mm, upside down)
_SCANS = {
    "a.pdf": [(3, 1.2, (3, -2), False), (1, -0.8, (-4, 2), False), ("blank", 0, (0, 0), False), (4, 2.1, (2, 5), True), (2, 0.0, (0, 0), False)],
    "b.pdf": [(1, 0.0, (0, 0), False), (2, -1.6, (5, 1), False), (3, 0.6, (-2, -3), True), (4, -0.4, (1, 1), False), ("grid", 0, (0, 0), False)],
    "c.pdf": [(1, 0.9, (2, 2), False), (3, -1.1, (-1, 4), False), (4, 0.3, (0, -2), False), ("gridw", 0, (0, 0), False)],
    "d.pdf": [(1, -0.5, (1, -1), False), (2, 0.4, (-2, 0), False), (3, 1.0, (0, 3), False), (4, -1.2, (3, 2), False)],
}


@pytest.fixture(scope="module")
def scans(tmp_path_factory) -> tuple[Path, dict[str, Path]]:
    folder = tmp_path_factory.mktemp("scans")
    template = template_pdf(folder / "vorlage.pdf", pages=4)
    document = fitz.open(template)
    paths = {}
    for seed, (pdf, pages) in enumerate(_SCANS.items()):
        images = []
        for index, (kind, tilt, shift, upside_down) in enumerate(pages):
            if kind == "blank":
                images.append(blank_image())
            elif kind in ("grid", "gridw"):
                images.append(grid_image(written=kind == "gridw", seed=seed))
            else:
                page = scribble(render_gray(document, kind), seed=seed * 10 + index)
                images.append(scan_image(page, tilt_deg=tilt, shift_mm=shift, upside_down=upside_down))
        paths[pdf] = image_pdf(folder / pdf, images)
    document.close()
    return template, paths


def _run(paths: dict[str, Path], template: Path | None) -> AutoResult:
    generator = run_auto_adjust([ScanSource(*item) for item in paths.items()], template=template)
    steps = 0
    try:
        while True:
            progress = next(generator)
            assert 0 < progress.done <= progress.total
            steps += 1
    except StopIteration as stop:
        assert steps >= sum(len(pages) for pages in _SCANS.values())
        return stop.value


def _expected_rotation(tilt: float, upside_down: bool) -> float:
    value = tilt + (180.0 if upside_down else 0.0)
    return value - 360.0 if value > 180.0 else value


def test_with_template_pages_are_sorted_straightened_and_laid_onto_the_template(scans):
    template, paths = scans
    result = _run(paths, template)
    assert result.used_template and result.slot_count == 4

    a, b, c = result.plans["a.pdf"], result.plans["b.pdf"], result.plans["c.pdf"]
    assert a.order == [2, 5, 1, 4, 3] and a.edits[3].deleted and a.notes == {3: NOTE_BLANK}
    assert b.order == [1, 2, 3, 4, 5] and b.notes == {5: NOTE_GRID} and 5 not in b.edits
    assert c.order == [1, MissingPage(2), 2, 3, 4] and c.notes == {4: NOTE_UNMATCHED} and c.missing_slots == [2]
    assert a.slot_of == {2: 1, 5: 2, 1: 3, 4: 4}  # Grundseiten numbers = template pages

    for pdf, plan in result.plans.items():
        for original, (kind, tilt, shift, upside_down) in enumerate(_SCANS[pdf], start=1):
            if not isinstance(kind, int):
                continue
            edit = plan.edits.get(original)
            rotation = edit.rotation_deg if edit else 0.0
            offset = (edit.offset_x_pt, edit.offset_y_pt) if edit else (0.0, 0.0)
            assert rotation == pytest.approx(_expected_rotation(tilt, upside_down), abs=0.15), (pdf, original)
            assert offset[0] == pytest.approx(-shift[0] * _MM, abs=0.6 * _MM), (pdf, original)
            assert offset[1] == pytest.approx(-shift[1] * _MM, abs=0.6 * _MM), (pdf, original)


def test_without_template_the_majority_decides_and_pages_align_to_each_other(scans):
    _template, paths = scans
    result = _run(paths, None)
    assert not result.used_template and result.slot_count == 4 and result.unsure_neighbours == []

    a, b, c = result.plans["a.pdf"], result.plans["b.pdf"], result.plans["c.pdf"]
    assert a.order == [2, 5, 1, 4, 3] and a.edits[3].deleted  # majority b, d: Grundseite 2 before 3
    assert b.order == [1, 2, 3, 4, 5] and c.order == [1, MissingPage(2), 2, 3, 4] and c.missing_slots == [2]
    assert b.slot_of == {1: 1, 2: 2, 3: 3, 4: 4}  # numbered in the consensus order, not in the order they were found
    # Grundseite 1 (a: page 2, b: page 1, c: page 1): after the edit all three lie on top of each other,
    # i.e. offset + scan shift is the same for everybody (the median page is the common target).
    lands = []
    for pdf, original in (("a.pdf", 2), ("b.pdf", 1), ("c.pdf", 1)):
        shift = _SCANS[pdf][original - 1][2]
        edit = result.plans[pdf].edits.get(original)
        offset = (edit.offset_x_pt, edit.offset_y_pt) if edit else (0.0, 0.0)
        lands.append((offset[0] + shift[0] * _MM, offset[1] + shift[1] * _MM))
    for x, y in lands[1:]:
        assert x == pytest.approx(lands[0][0], abs=0.8 * _MM) and y == pytest.approx(lands[0][1], abs=0.8 * _MM)
    assert result.plans["b.pdf"].edits[3].rotation_deg == pytest.approx(_expected_rotation(0.6, True), abs=0.15)
