"""Second scans of the same sheet: which pages are proposed for deletion, and what is never proposed."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from PIL import Image, ImageDraw

from korrektor.core.domain.scan_page_order import NOTE_DUPLICATE, PageFinding, SlotAssignment, drop_copies, plan_page_order
from korrektor.infrastructure.imaging import page_copies
from korrektor.infrastructure.imaging.page_copies import copy_pairs, find_copies, same_sheet
from korrektor.infrastructure.imaging.scan_pages import ScannedPage, read_page
from tests.scan_fixtures import grid_image, image_pdf, other_scanner, render_gray, scan_image, template_pdf, write_lines


@pytest.fixture(scope="module")
def printed(tmp_path_factory) -> Image.Image:
    """An exam page as printed: text, boxes, a frame."""
    with fitz.open(template_pdf(tmp_path_factory.mktemp("copies") / "t.pdf", pages=1)) as document:
        return render_gray(document, 1)


def _pages(tmp_path: Path, *images: Image.Image) -> list[ScannedPage]:
    with fitz.open(image_pdf(tmp_path / "scan.pdf", list(images))) as document:
        return [read_page(document, "scan.pdf", number) for number in range(1, len(images) + 1)]


def _with_word(image: Image.Image) -> Image.Image:
    """The same sheet with one more word at the bottom."""
    image = image.copy()
    ImageDraw.Draw(image).line([(200 + 6 * step, 1080 - 12 * (step % 2)) for step in range(12)], fill=60, width=2)
    return image


@pytest.mark.parametrize("turned", [False, True], ids=["richtig-herum", "ueber-kopf"])
def test_the_same_sheet_is_recognised_from_another_scanner(tmp_path, printed, turned):
    sheet = write_lines(printed, seed=1, lines=8, left=0.12, top=0.5)
    first, second = _pages(tmp_path, scan_image(sheet, tilt_deg=0.8, shift_mm=(2, -1)), scan_image(other_scanner(sheet), tilt_deg=-0.6, shift_mm=(-2, 2), upside_down=turned))
    assert same_sheet(first, second) > 0.9
    assert second.quarter == 0.0  # the comparison leaves no trace


def test_a_written_extra_sheet_is_recognised_too(tmp_path):
    sheet = write_lines(grid_image(written=False), seed=2, lines=12)
    first, second = _pages(tmp_path, scan_image(sheet, tilt_deg=0.5), scan_image(other_scanner(sheet), tilt_deg=-0.7, shift_mm=(1, 2)))
    assert same_sheet(first, second) is not None


@pytest.mark.parametrize("difference", ["andere Handschrift", "ein Wort mehr", "unbeschrieben"])
def test_the_same_grundseite_with_other_writing_is_never_certain(tmp_path, printed, difference):
    sheet = write_lines(printed, seed=3, lines=8, left=0.12, top=0.5)
    other = {"andere Handschrift": write_lines(printed, seed=4, lines=8, left=0.12, top=0.5), "ein Wort mehr": _with_word(sheet), "unbeschrieben": printed}[difference]
    first, second = _pages(tmp_path, scan_image(sheet, tilt_deg=0.4), scan_image(other_scanner(other), tilt_deg=-0.4))
    assert same_sheet(first, second) is None and same_sheet(second, first) is None


def test_two_empty_grid_sheets_are_not_certain(tmp_path):
    first, second = _pages(tmp_path, grid_image(written=False), other_scanner(grid_image(written=False, tilt_deg=0.5)))
    assert same_sheet(first, second) is None


def _fake(number: int, **flags) -> ScannedPage:
    return ScannedPage("a.pdf", number, 100.0, 100.0, None, flags.pop("blank", False), **flags)


def _found(monkeypatch, pages: list[ScannedPage], assignment: SlotAssignment, presence=lambda kept, other: 0.95) -> dict[int, int]:
    """`find_copies` with a given comparison instead of real images."""
    monkeypatch.setattr(page_copies, "same_sheet", presence)
    search = find_copies(copy_pairs(pages, assignment))
    while True:
        try:
            next(search)
        except StopIteration as stop:
            return stop.value


def test_marked_pages_stay_then_old_ones_then_the_earlier_one(monkeypatch):
    doubled = SlotAssignment({2: 0}, {1: NOTE_DUPLICATE}, {1: 2})
    assert _found(monkeypatch, [_fake(1), _fake(2)], doubled) == {2: 1}
    assert _found(monkeypatch, [_fake(1, new=True), _fake(2)], doubled) == {1: 2}
    assert _found(monkeypatch, [_fake(1), _fake(2, marked=True)], doubled) == {1: 2}
    assert _found(monkeypatch, [_fake(1, marked=True), _fake(2, marked=True)], doubled) == {}
    assert _found(monkeypatch, [_fake(1, fixed=True), _fake(2, fixed=True)], doubled) == {}


def test_every_page_is_used_once_and_the_best_pair_wins(monkeypatch):
    """Extra sheets 1 (old), 2 and 3 (new) all look alike: only one of the new ones can be the same sheet."""
    pages = [_fake(1), _fake(2, new=True), _fake(3, new=True), _fake(4, blank=True)]
    assert _found(monkeypatch, pages, SlotAssignment(), lambda kept, other: 0.91 + other.page / 100) == {3: 1}


def test_the_kept_page_takes_the_grundseite_over_and_the_copy_is_deleted_without_a_hint():
    assignment = SlotAssignment({2: 0, 3: 1}, {1: NOTE_DUPLICATE}, {1: 2})
    drop_copies(assignment, {2: 1})
    assert (assignment.slot_of, assignment.notes, assignment.rival_of) == ({3: 1, 1: 0}, {}, {})
    plan = plan_page_order([PageFinding(1), PageFinding(2), PageFinding(3)], assignment, [0, 1])
    assert (plan.order, plan.deleted, plan.notes, plan.copy_of) == ([1, 3, 2], {2}, {}, {2: 1})
