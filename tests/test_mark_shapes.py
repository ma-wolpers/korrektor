"""Shapes with their own width and height, and the highlighter: drawing, order, hits (no window)."""

from __future__ import annotations

import time

import fitz
import numpy
import pytest
from PIL import Image, ImageChops

from korrektor.core.domain.mark_colors import MARK_COLORS, highlight_tint
from korrektor.core.domain.mark_geometry import BoxExtent
from korrektor.core.domain.mark_hit import is_hit
from korrektor.core.domain.mark_order import bottom_to_top
from korrektor.core.domain.mark_symbols import MARK_SYMBOLS, Resize, is_highlight
from korrektor.core.domain.mark_tools import MARK_TOOLS
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.pdf.mark_stamps import add_mark_stamp
from korrektor.infrastructure.rendering.mark_blend import PageImages, multiplied
from korrektor.infrastructure.rendering.mark_renderer import EXPORT_PX_PER_PT, MarkStyle, export_px_per_pt, render_mark, render_mark_image

BOXES = [symbol for symbol in MARK_SYMBOLS if symbol.resize is Resize.BOX]
PAGE = BoxExtent(595.0, 842.0)


def _mark(content: str, name: str = "m", x: float = 150.0, y: float = 120.0, color: str = "#d62828", **fields) -> PdfAnnotation:
    return PdfAnnotation(name, "Anna.pdf", 1, "symbol", content, color, x, y, **{"font_size": 20.0, **fields})


def _style(content: str, width: float, height: float, font_size: float = 20.0) -> MarkStyle:
    return MarkStyle("symbol", content, "#d62828", font_size, geometry=BoxExtent(width, height))


@pytest.mark.parametrize("symbol", BOXES, ids=lambda s: s.key)
def test_a_shape_is_as_large_as_it_says_and_its_size_is_only_the_line_width(symbol):
    def ink(font_size: float):
        image = render_mark_image(_style(symbol.content, 100.0, 40.0, font_size), EXPORT_PX_PER_PT).getchannel("A")
        left, top, right, bottom = image.getbbox()
        filled = numpy.count_nonzero(numpy.asarray(image)) / ((right - left) * (bottom - top))
        return (right - left) / EXPORT_PX_PER_PT, (bottom - top) / EXPORT_PX_PER_PT, filled

    thin, thick = ink(14.0), ink(40.0)
    assert thin[:2] == pytest.approx((100.0, 40.0), abs=0.2) and thick[:2] == pytest.approx(thin[:2], abs=0.01)
    assert bool(thick[2] > 1.5 * thin[2]) is (not symbol.highlights)


@pytest.mark.parametrize("symbol", BOXES, ids=lambda s: s.key)
def test_a_shape_as_large_as_the_page_stays_affordable(symbol):
    """At 600 dpi it would be 35 million pixels; the preview is redrawn at every step of a drag."""
    style = _style(symbol.content, PAGE.width_pt, PAGE.height_pt)
    assert 250 / 72 < export_px_per_pt(style) < EXPORT_PX_PER_PT
    exported = render_mark(style, export_px_per_pt(style))
    assert exported.width_px * exported.height_px < 8_800_000
    assert exported.unturned_pt == pytest.approx((PAGE.width_pt, PAGE.height_pt), abs=6.0)  # plus the margin
    started = time.perf_counter()
    render_mark(style, 1.0)
    assert time.perf_counter() - started < 1.0
    assert export_px_per_pt(_style(symbol.content, 200.0, 60.0)) == EXPORT_PX_PER_PT


def test_a_highlighter_always_lies_below_everything_else():
    marks = [_mark("✓", "tick"), _mark("sym:highlight", "first"), _mark("sym:frame", "frame"), _mark("sym:highlight", "second")]
    assert [mark.annotation_id for mark in bottom_to_top(marks)] == ["first", "second", "tick", "frame"]
    assert not is_highlight("text", "sym:highlight")


@pytest.mark.parametrize("color", MARK_COLORS.values(), ids=MARK_COLORS)
def test_black_writing_stays_readable_under_every_tint(color):
    def luminance(hex_color: str) -> float:
        channels = [int(hex_color[start:start + 2], 16) / 255 for start in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    assert (luminance(highlight_tint(color)) + 0.05) / 0.05 >= 6.9


def _page_with_writing() -> tuple[fitz.Document, fitz.Page]:
    document = fitz.open()
    page = document.new_page(width=300, height=240)
    page.insert_text((60, 125), "Das ist eine Antwort", fontsize=20)
    return document, page


def _raster(page: fitz.Page, scale: float, *, marks: bool) -> Image.Image:
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), annots=marks)
    return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def test_the_preview_of_overlapping_highlighters_is_what_the_pdf_shows():
    """Writing stays black, and where two overlap both colours multiply."""
    scale = 2.0
    marks = [
        _mark("sym:highlight", "a", 120.0, 120.0, "#facc15", geometry=BoxExtent(120.0, 30.0)),
        _mark("sym:highlight", "b", 180.0, 124.0, "#1d4ed8", geometry=BoxExtent(120.0, 30.0)),
    ]
    document, page = _page_with_writing()
    plain = _raster(page, scale, marks=False)
    for mark in marks:
        add_mark_stamp(page, mark)
    in_pdf = _raster(page, scale, marks=True)
    document.close()

    preview = plain.copy()
    for mark in marks:
        image = render_mark_image(MarkStyle.of(mark), scale)
        corner = round(mark.x * scale - image.width / 2), round(mark.y * scale - image.height / 2)
        pages = PageImages()
        pages.add(preview, 0, 0)
        laid = multiplied(image, pages.patch(*corner, image.size))
        preview.paste(laid, corner, laid)

    # Each area without its antialiased edges: only the first, both, only the second.
    for inside in ((132, 224, 234, 264), (246, 224, 354, 264), (366, 224, 468, 264)):
        difference = ImageChops.difference(preview.crop(inside), in_pdf.crop(inside))
        assert numpy.asarray(difference).max() <= 3
        assert numpy.asarray(in_pdf.crop(inside)).min() < 20  # the writing is still black
        assert ImageChops.difference(plain.crop(inside), in_pdf.crop(inside)).getbbox() is not None


@pytest.mark.parametrize("scale", [1.0, 2.2, 8.0])
@pytest.mark.parametrize("rotation", [0.0, 20.0])
@pytest.mark.parametrize("symbol", BOXES, ids=lambda s: s.key)
def test_a_shape_has_no_dark_edge_in_the_pdf(symbol, rotation, scale):
    """Between paper and shape there are only mixtures of the two, at every zoom of the viewer."""
    document = fitz.open()
    page = document.new_page(width=300, height=240)
    mark = _mark(symbol.content, geometry=BoxExtent(120.0, 40.0), color="#facc15", rotation_deg=rotation)
    add_mark_stamp(page, mark)
    pixels = numpy.asarray(_raster(page, scale, marks=True)).reshape(-1, 3).astype(int)
    document.close()
    ink = highlight_tint("#facc15") if symbol.highlights else "#facc15"
    assert (pixels.min(axis=0) >= numpy.array([int(ink[start:start + 2], 16) for start in (1, 3, 5)]) - 3).all()


def test_there_is_white_paper_beside_the_page():
    pages = PageImages()
    pages.add(Image.new("RGB", (10, 10), "#000000"), 0, 5)
    patch = pages.patch(5, 0, (10, 10))
    assert patch.getpixel((0, 0)) == (255, 255, 255) and patch.getpixel((0, 6)) == (0, 0, 0) and patch.getpixel((6, 6)) == (255, 255, 255)


@pytest.mark.parametrize(
    ("content", "place", "hit"),
    [
        ("✓", (0, 0), True), ("✓", (51, 0), True), ("✓", (53, 0), False),
        ("sym:frame", (0, 0), False), ("sym:frame", (48, 0), True), ("sym:frame", (40, 0), False), ("sym:frame", (49, 19), True),
        ("sym:highlight", (0, 0), False), ("sym:highlight", (0, 18), True),
        ("sym:circle", (0, 0), False), ("sym:circle", (0, 19), True), ("sym:circle", (49, 19), False), ("sym:circle", (48, 0), True),
    ],
)
def test_shapes_are_hit_only_at_their_rim(content, place, hit):
    assert is_hit("symbol", content, place, (100, 40), margin=2.0, rim=5.0) is hit


def test_a_tiny_shape_is_hit_everywhere_and_a_text_that_reads_like_a_symbol_is_a_text():
    assert is_hit("symbol", "sym:frame", (0, 0), (9, 9), margin=2.0, rim=5.0)
    assert is_hit("symbol", "sym:circle", (0, 0), (9, 9), margin=2.0, rim=5.0)
    assert is_hit("text", "sym:circle", (49, 19), (100, 40), margin=2.0, rim=5.0)


def test_the_palette_separates_signs_from_what_is_drawn():
    drawing = {tool.key for tool in MARK_TOOLS if tool.draws}
    assert drawing == {"arrow_straight", "strike", "wavy", "highlight", "frame", "circle", "underline", "bracket", "ink", "text"}
