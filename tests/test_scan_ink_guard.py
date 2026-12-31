"""Auto-Justierung: writing and print never leave the page - the right place under much writing, and the guard behind it."""

from __future__ import annotations

import random
from pathlib import Path

import fitz
import numpy as np
import pytest
from PIL import Image, ImageDraw

from korrektor.core.domain.scan_page_order import NOTE_EDGE, join_notes
from korrektor.infrastructure.imaging.ink_guard import ink_box, keep_ink
from korrektor.infrastructure.imaging.page_raster import fit_to_shape, rasterize_page
from korrektor.infrastructure.imaging.print_scale import fit_scale
from korrektor.infrastructure.imaging.registration import align_shift
from korrektor.infrastructure.imaging.scan_auto_adjust import ScanSource, run_auto_adjust
from korrektor.infrastructure.imaging.scan_pages import SCALE, ScannedPage, oriented_raster, read_page
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform
from tests.scan_fixtures import A4, MM, grid_image, image_pdf, render_gray, scan_image, shrunk_print, template_pdf, write_lines


def _sparse_template(path: Path) -> Path:
    """Two exam pages with hardly any print: header, task number, page number - the rest is room to write."""
    document = fitz.open()
    for index in range(2):
        page = document.new_page(width=A4[0], height=A4[1])
        page.insert_text((60, 50), "Klausur Nr. 9 - Testthema", fontsize=11)
        page.insert_text((60, 90 + index * 30), f"Aufgabe {index + 1}", fontsize=12)
        page.insert_text((440, 810), f"Seite {index + 1}", fontsize=12)
    document.save(path)
    document.close()
    return path


def _on_grid(image: Image.Image) -> Image.Image:
    """The page printed on squared paper."""
    return Image.fromarray(np.minimum(np.asarray(image), np.asarray(grid_image(written=False).resize(image.size))))


def _read(tmp_path: Path, image: Image.Image) -> ScannedPage:
    with fitz.open(image_pdf(tmp_path / "scan.pdf", [image])) as document:
        return read_page(document, "scan.pdf", 1)


def _lost(scanned: ScannedPage, edit: PageEdit) -> int:
    """Dark pixels of the scan that ``edit`` moves off the page."""
    transform = edit_transform(scanned.width, scanned.height, edit)
    a, b, c, d, e, f = transform.affine()
    y, x = (np.nonzero(scanned.raster < 150)[axis] / SCALE + 0.5 / SCALE for axis in (0, 1))
    new_x, new_y = a * x + b * y + c, d * x + e * y + f
    width, height = transform.target_size
    return int(((new_x < 0) | (new_x > width) | (new_y < 0) | (new_y > height)).sum())


@pytest.mark.parametrize("printed", [1.0, 0.96])
@pytest.mark.parametrize("grid", [False, True], ids=["weiss", "karo"])
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_a_page_full_of_writing_is_laid_onto_its_little_print(tmp_path, seed, grid, printed):
    """The phase correlation of the whole page missed 55 of 80 such pages by up to 4.5 cm."""
    rng = random.Random(seed)
    shift = (rng.uniform(-3, 3), rng.uniform(-3, 3))
    with fitz.open(_sparse_template(tmp_path / "t.pdf")) as template:
        reference = rasterize_page(template, seed % 2 + 1, SCALE)
        page = render_gray(template, seed % 2 + 1)
    page = write_lines(shrunk_print(_on_grid(page) if grid else page, printed), seed, lines=25, left=0.08, top=0.1)
    scanned = _read(tmp_path, scan_image(page, tilt_deg=rng.uniform(-1, 1), shift_mm=shift))
    scale, offset = fit_scale(reference, scanned)
    assert scale == pytest.approx(1 / printed, abs=0.005)
    assert offset == pytest.approx([-scale * value * MM for value in shift], abs=1.0 * MM)
    if printed == 1.0:
        dx, dy = align_shift(reference, fit_to_shape(oriented_raster(scanned, 0.0), reference.shape))
        assert (dx / SCALE, dy / SCALE) == pytest.approx([value * MM for value in shift], abs=1.0 * MM)


def _marked(*boxes: tuple[int, int, int, int], base: Image.Image | None = None) -> Image.Image:
    """A sheet (827 × 1169 px, 100 dpi) with dark strokes in ``boxes``."""
    image = (base or Image.new("L", (827, 1169), 255)).copy()
    for box in boxes:
        ImageDraw.Draw(image).rectangle(box, fill=40)
    return image


def test_the_shift_stops_where_the_writing_would_leave_the_page(tmp_path):
    scanned = _read(tmp_path, _marked((40, 300, 300, 320), (400, 1100, 600, 1120)))
    free = PageEdit(offset_x_pt=-20.0, offset_y_pt=25.0)
    assert keep_ink(scanned, free) is free
    kept = keep_ink(scanned, PageEdit(offset_x_pt=-60.0, offset_y_pt=80.0))
    assert kept.offset_x_pt == pytest.approx(-40 * 0.72, abs=1.5) and kept.offset_y_pt == pytest.approx((1169 - 1120) * 0.72, abs=1.5)
    assert _lost(scanned, kept) == 0 and _lost(scanned, PageEdit(offset_x_pt=-60.0)) > 0


def test_writing_that_fits_no_enlargement_and_no_rotation_keeps_the_page_as_it_was(tmp_path):
    across = _read(tmp_path, _marked((8, 300, 100, 320), (700, 300, 818, 320)))
    enlarged = keep_ink(across, PageEdit(scale=1.05))
    assert enlarged.scale == 1.0 and _lost(across, enlarged) == 0
    corners = _read(tmp_path, _marked((8, 8, 60, 20), (760, 8, 818, 20), (8, 1148, 60, 1160), (760, 1148, 818, 1160)))
    turned = keep_ink(corners, PageEdit(rotation_deg=182.0, offset_x_pt=5.0))
    assert turned.rotation_deg == 180.0 and _lost(corners, turned) == 0


def test_empty_paper_lines_shadows_and_dust_may_leave_the_page(tmp_path):
    away = PageEdit(rotation_deg=1.0, offset_x_pt=-40.0, offset_y_pt=-40.0)
    grid = _read(tmp_path, grid_image(written=False, tilt_deg=1.0))
    assert keep_ink(grid, away) is away
    written = _read(tmp_path, scan_image(write_lines(grid_image(written=False), 3, left=0.3, top=0.2), tilt_deg=0.7, upside_down=True))
    turned = PageEdit(rotation_deg=round(written.skew + 180.0, 2), offset_x_pt=-15.0, offset_y_pt=15.0)
    assert keep_ink(written, turned) is turned  # the ends of the lines do not count as writing
    shadows = _marked((0, 0, 826, 8), (0, 0, 8, 1168), (300, 1160, 500, 1168), (20, 600, 21, 601), (400, 500, 420, 520))
    assert keep_ink(_read(tmp_path, shadows), away) is away


def test_the_ink_box_is_measured_from_the_center_after_the_rotation(tmp_path):
    scanned = _read(tmp_path, _marked((100, 200, 199, 219)))
    left, top, right, bottom = ink_box(scanned, 0.0)
    center = (827 / 2, 1169 / 2)
    assert (left, right) == pytest.approx([(x - center[0]) * 0.72 for x in (100, 200)], abs=1.5)
    assert (top, bottom) == pytest.approx([(y - center[1]) * 0.72 for y in (200, 220)], abs=1.5)
    assert ink_box(scanned, 180.0) == pytest.approx((-right, -bottom, -left, -top), abs=1.5)


def test_a_page_held_back_is_named_and_keeps_its_ink(tmp_path):
    """The print was scanned 12 mm too low, but the person wrote to the upper edge: the page stops and asks to be checked."""
    with fitz.open(template_pdf(tmp_path / "t.pdf", pages=2)) as template:
        images = [scan_image(write_lines(render_gray(template, number), number, lines=8, top=0.5), shift_mm=(0, 12)) for number in (1, 2)]
    images[0] = _marked((300, 14, 420, 30), base=images[0])
    path = image_pdf(tmp_path / "a.pdf", images)
    generator = run_auto_adjust([ScanSource("a.pdf", path)], template=tmp_path / "t.pdf")
    try:
        while True:
            next(generator)
    except StopIteration as stop:
        plan = stop.value.plans["a.pdf"]
    assert NOTE_EDGE in plan.notes[1] and NOTE_EDGE not in plan.notes.get(2, "")
    assert plan.edits[2].offset_y_pt == pytest.approx(-12 * MM, abs=1.0 * MM)
    with fitz.open(path) as document:
        assert _lost(read_page(document, "a.pdf", 1), plan.edits.get(1, PageEdit())) == 0


def test_hints_are_joined():
    assert join_notes("", NOTE_EDGE) == NOTE_EDGE and join_notes("unsicher", NOTE_EDGE) == "unsicher · Rand prüfen"
