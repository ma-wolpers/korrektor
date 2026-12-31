"""Handwriting scanned upside down is turned by its layout: even left margin, start at the top of the sheet."""

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from korrektor.core.domain.scan_page_order import NOTE_TURNED, NOTE_UNMATCHED, PageFinding, SlotAssignment, plan_page_order
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoResult, ScanSource, run_auto_adjust
from korrektor.infrastructure.imaging.writing_direction import is_upside_down, uprightness
from tests.scan_fixtures import blank_image, grid_image, image_pdf, scan_image, template_pdf, write_lines


def _small(image: Image.Image) -> np.ndarray:
    """Raster at the analysis resolution (the fixtures draw at 100 dpi)."""
    return np.asarray(image.resize((image.width // 2, image.height // 2), Image.Resampling.BOX))


def _run(path: Path, template: Path | None = None) -> AutoResult:
    """Analyse one person's PDF."""
    generator = run_auto_adjust([ScanSource("a.pdf", path)], template=template)
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        return stop.value


@pytest.mark.parametrize("lines", [6, 14, 26], ids=["wenig", "halb", "voll"])
@pytest.mark.parametrize("paper", ["weiß", "kariert"])
def test_written_page_tells_which_way_up_it_is(paper, lines):
    sheet = blank_image() if paper == "weiß" else grid_image(written=False)
    page = write_lines(sheet, seed=lines, lines=lines)
    assert not is_upside_down(uprightness(_small(page)))
    assert is_upside_down(uprightness(_small(page.rotate(180))))


def test_unclear_pages_are_left_alone():
    """Empty sheets, one line, centred lines over the whole page and sheets written sideways give no reason to turn."""
    sideways = write_lines(Image.new("L", (1169, 827), 250), seed=1, lines=20)
    pages = [
        blank_image(),
        grid_image(written=False),
        write_lines(blank_image(), seed=2, lines=1, top=0.9),
        write_lines(blank_image(), seed=3, lines=27, centred=True),
        sideways.rotate(90, expand=True),
        sideways.rotate(-90, expand=True),
    ]
    assert not any(is_upside_down(uprightness(_small(page))) for page in pages)


def test_upside_down_extra_sheet_is_turned_and_marked_for_review(tmp_path):
    template = template_pdf(tmp_path / "vorlage.pdf", pages=2)
    upright = write_lines(grid_image(written=False), seed=4)
    sheets = [scan_image(upright), scan_image(upright, tilt_deg=1.0, upside_down=True)]
    plan = _run(image_pdf(tmp_path / "a.pdf", sheets), template).plans["a.pdf"]
    assert plan.notes == {1: NOTE_UNMATCHED, 2: NOTE_TURNED}
    assert abs(plan.edits[1].rotation_deg if 1 in plan.edits else 0.0) < 1
    assert plan.edits[2].rotation_deg == pytest.approx(-179.0, abs=0.2)


def test_single_submission_without_template_turns_its_upside_down_pages(tmp_path):
    """With one person every page is its own Grundseite: no majority, only the writing can tell."""
    pages = [write_lines(blank_image(), seed=5), write_lines(blank_image(), seed=6).rotate(180)]
    plan = _run(image_pdf(tmp_path / "a.pdf", pages)).plans["a.pdf"]
    turned = {page for page, edit in plan.edits.items() if abs(edit.rotation_deg) > 90}
    assert turned == {2} and plan.notes == {2: NOTE_TURNED}


def test_turned_page_keeps_a_stronger_hint():
    findings = [PageFinding(1, scores=(0.9,), turned_by_writing=True)]
    plan = plan_page_order(findings, SlotAssignment({1: 0}, {1: "unsicher"}), [0])
    assert plan.notes == {1: "unsicher"}
