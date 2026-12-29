"""Freehand strokes without a window: simplifying, hits, drawing, preview = PDF."""

from __future__ import annotations

import math

import fitz
import numpy
import pytest
from PIL import Image

from korrektor.core.domain.mark_geometry import InkPath
from korrektor.core.domain.mark_hit import is_hit
from korrektor.core.domain.mark_ink import TOLERANCE_PT, distance_to_stroke, drawn_stroke, simplified
from korrektor.core.domain.mark_labels import mark_label
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.pdf.mark_stamps import add_mark_stamp
from korrektor.infrastructure.rendering.mark_renderer import EXPORT_PX_PER_PT, MarkStyle, export_px_per_pt, render_mark, render_mark_image

HOOK = InkPath(((-30.0, -20.0), (30.0, -20.0), (30.0, 20.0)))


def _ink(path: InkPath, **fields) -> PdfAnnotation:
    return PdfAnnotation("i", "Anna.pdf", 1, "ink", "", "#d62828", 150.0, 120.0, geometry=path, **{"font_size": 20.0, **fields})


def _wave(count: int) -> list[tuple[float, float]]:
    return [(100 + 200 * step / count, 100 + 30 * math.sin(step / count * 12)) for step in range(count + 1)]


def test_a_straight_way_keeps_its_ends_and_a_curve_its_form():
    assert simplified([(0, 0), (1, 0.1), (2, 0), (9, 0)], 0.25) == [(0, 0), (9, 0)]
    way = _wave(2000)
    kept = simplified(way, TOLERANCE_PT)
    assert len(kept) < 60 and kept[0] == way[0] and kept[-1] == way[-1]
    assert max(distance_to_stroke(point, kept) for point in way) <= TOLERANCE_PT


def test_a_closed_way_stays_closed():
    ring = [(50 * math.cos(turn / 20), 50 * math.sin(turn / 20)) for turn in range(126)] + [(50.0, 0.0)]
    kept = simplified(ring, TOLERANCE_PT)
    assert kept[0] == kept[-1] == (50.0, 0.0) and len(kept) > 10


def test_the_anchor_is_the_middle_and_a_dot_is_a_stroke_too():
    anchor, path = drawn_stroke([(100.0, 50.0), (160.0, 50.0), (160.0, 90.0)])
    assert anchor == (130.0, 70.0) and path == HOOK and path.size_pt == (60.0, 40.0)
    assert drawn_stroke([(7.0, 8.0)]) == ((7.0, 8.0), InkPath(((0.0, 0.0),)))
    assert HOOK.scaled(0.5).size_pt == (30.0, 20.0)


@pytest.mark.parametrize(("place", "hit"), [((0, -20), True), ((0, -24), True), ((0, -26), False), ((0, 0), False), ((30, 24), True), ((-30, 20), False)])
def test_a_stroke_is_hit_at_its_line_and_not_in_its_box(place, hit):
    assert is_hit("ink", "", place, HOOK.size_pt, margin=2.0, rim=5.0, stroke=HOOK.points_pt) is hit
    assert not is_hit("ink", "", place, (0, 0), margin=2.0, rim=5.0)  # without points there is nothing


@pytest.mark.parametrize("fields", [{}, {"rotation_deg": 90.0}, {"mirrored": True}, {"rotation_deg": 30.0, "mirrored": True}], ids=str)
def test_the_stamp_lies_where_the_stroke_was_drawn(fields):
    """The points themselves, turned and mirrored by hand, are red in the PDF; the empty corner is white."""
    document = fitz.open()
    page = document.new_page(width=300, height=240)
    add_mark_stamp(page, _ink(HOOK, **fields))
    pixmap = page.get_pixmap(matrix=fitz.Matrix(3, 3))
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    document.close()

    def color(u: float, v: float) -> tuple[int, ...]:
        """Pixel at a place of the unturned stroke."""
        turn = math.radians(fields.get("rotation_deg", 0.0))
        u = -u if fields.get("mirrored") else u
        return image.getpixel((round(3 * (150 + u * math.cos(turn) + v * math.sin(turn))), round(3 * (120 - u * math.sin(turn) + v * math.cos(turn)))))

    for place in ((-29, -20), (0, -20), (30, -20), (30, 0), (30, 19)):
        assert color(*place)[1] < 90, place
    assert color(-25, 15) == color(0, 0) == (255, 255, 255)


def test_a_plus_makes_a_stroke_thicker_but_not_longer():
    def ink(font_size: float):
        alpha = numpy.asarray(render_mark_image(MarkStyle.of(_ink(HOOK, font_size=font_size)), EXPORT_PX_PER_PT).getchannel("A"))
        rows, columns = numpy.nonzero(alpha.any(axis=1))[0], numpy.nonzero(alpha.any(axis=0))[0]
        return (columns[-1] - columns[0]) / EXPORT_PX_PER_PT, (rows[-1] - rows[0]) / EXPORT_PX_PER_PT

    thin, thick = ink(20.0), ink(40.0)
    line = 0.09 * 20 * 4 / 3
    assert thin == pytest.approx((60 + line, 40 + line), abs=0.3) and thick == pytest.approx((60 + 2 * line, 40 + 2 * line), abs=0.3)


def test_large_empty_and_tiny_strokes_are_drawn():
    page = MarkStyle.of(_ink(InkPath(((-280.0, -400.0), (280.0, 400.0)))))
    exported = render_mark(page, export_px_per_pt(page))
    assert exported.width_px * exported.height_px < 9_000_000
    assert render_mark(MarkStyle.of(_ink(InkPath(()))), 2.0).width_px == 1  # a damaged file must not stop the export
    dot = render_mark_image(MarkStyle.of(_ink(InkPath(((0.0, 0.0),)))), EXPORT_PX_PER_PT).getchannel("A").getbbox()
    assert dot[2] - dot[0] == dot[3] - dot[1] >= 18


def test_a_stroke_survives_saving_and_has_a_name():
    mark = _ink(HOOK)
    assert PdfAnnotation.from_dict(mark.to_dict()) == mark and mark_label(mark) == "Freihand" and mark.is_handwriting
