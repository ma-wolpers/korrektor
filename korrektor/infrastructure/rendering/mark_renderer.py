"""The single renderer for correction marks: canvas preview and PDF export use the same image.

Every mark (symbol or comment) becomes a transparent PNG whose centre is the mark's
anchor point ``PdfAnnotation.x/y``. The canvas shows it scaled to the zoom
(``px_per_pt`` = canvas pixels per PDF point), the export stamps it at
``EXPORT_PX_PER_PT`` (600 dpi) into the PDF. Because both come from the same pixels,
preview and PDF can no longer drift apart (the former FreeText export needed ten
per-rotation correction constants and still drifted by up to 24 pt).

Order of operations (the stored state is ``rotation_deg`` + ``mirrored``): the
unrotated image is mirrored horizontally first (if ``mirrored``), then rotated
counter-clockwise by ``rotation_deg`` (Pillow's ``rotate`` direction, same as Tk/PDF).

What is drawn:

Size: 1 em = ``font_size`` × ``EM_PER_FONT_SIZE`` (the former on-screen size) × the
symbol's catalog ``scale`` (evens out glyphs that are naturally small or large). A line is as
long and a frame as wide and high as its ``geometry`` says (`mark_geometry`), whatever its size.

A highlighter is drawn in its light tint, opaque. That it multiplies with the page is done where
it meets the page: by the stamp in the PDF (``mark_stamps``) and by `mark_blend` in the preview.

* ``annotation_type == "symbol"``: a catalog symbol (``mark_symbols``) - a glyph in
  Segoe UI Semibold / Segoe UI Symbol (``mark_fonts``) or a drawn shape (``mark_shapes``); unknown content (e.g. the
  removed △) is drawn as plain glyph text, so no stored mark ever disappears.
* ``annotation_type == "ink"``: a freehand stroke through the points of its geometry.
* ``annotation_type == "text"``: the comment, set by matplotlib in its font (``mark_fonts.text_font``;
  characters that font lacks come from the next one).
  Text between unescaped ``$…$`` is matplotlib mathtext (any number of formulas per
  comment, mixed with text; ``\\$`` is a literal dollar), after ``formula_source``
  translated what mathtext writes differently from LaTeX (``\\le``, ``$$…$$`` …). An odd number of unescaped
  ``$`` or an invalid formula draws the comment as typed, ``$`` visible, so it is
  recognisable that nothing was set (``validate_mark_text`` explains why). With ``text_paper``
  it lies on a light, not quite opaque background as large as its image; the background turns with it.

matplotlib is loaded inside ``_render_text`` only (the first comment or formula,
``matplotlib_loader``), so importing this module - which the GUI does for
``MarkStyle`` and ``validate_mark_text`` - does not load it at start.

Caching (all keys are immutable values, never ids, so a changed text, colour, size,
rotation, mirroring or zoom always yields a new key and no stale image can appear):

1. ``_base_image(style without rotation, mirroring and background)`` - the untransformed RGBA image at
   export resolution, ``lru_cache(256)``. Never mutated. Marks with a ``geometry`` are not
   kept: they are drawn in 1-5 ms, every step of a drag has another length, and a long line
   takes a lot of memory at 600 dpi.
2. ``_transformed_png(style, px_per_pt)`` - resized, mirrored, laid on its background, rotated, PNG-encoded,
   ``lru_cache(512)``; ``px_per_pt`` rounded to 0.01.

Shapes with a width and height and freehand strokes can be as large as the page (`_area_pt`); at
600 dpi one image would take over 100 MB. So the PDF gets at most `_MAX_SHAPE_PIXELS` of them
(`export_px_per_pt`; a frame around the whole page still has almost 300 dpi), and the preview
draws them only as finely as it needs (`_drawing_px_per_pt`).

Texts in the preview: matplotlib needs 0.2 s and more for each new size, too slow while the
user drags a corner. So the preview scales a text from a few fixed sizes (`_drawn_text_size`,
always from at least as many pixels as it shows). The PDF is always set in the exact size.
GRENZE(vorschau-text): matplotlib rounds letter widths to whole pixels per font size, so a
text is up to 1.5 % wider or narrower in the preview than in the PDF (around the same centre).
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

from PIL import Image, ImageColor, ImageDraw, ImageFont

from korrektor.core.domain.formula_source import mathtext_comment
from korrektor.core.domain.mark_colors import DEFAULT_MARK_COLOR, PAPER_COLOR, TEXT_PAPER_OPACITY, highlight_tint
from korrektor.core.domain.mark_geometry import EM_PER_FONT_SIZE, BoxExtent, InkPath, LineExtent, MarkGeometry, geometry_for, symbol_em_pt
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import SYMBOL_BY_CONTENT, SYMBOL_BY_KEY, default_rotation_deg, is_highlight
from korrektor.core.domain.mark_transform import MAX_MARK_SIZE_PT, wrap_rotation_deg
from korrektor.core.domain.text_fonts import STANDARD_TEXT_FONT
from korrektor.infrastructure.rendering.mark_fonts import TEXT_FONT_PATH, TextFont, font_for_char, font_for_text, text_font
from korrektor.infrastructure.rendering.matplotlib_loader import MATHTEXT_RC, font_properties, matplotlib_kit, thicker
from korrektor.infrastructure.rendering.mark_shapes import (
    BOX_SHAPES,
    DRAWN_SHAPES,
    LINE_SHAPES,
    TRANSPARENT,
    crop_to_ink,
    draw_combo,
    draw_ink,
    stroke_width,
)

EXPORT_DPI = 600
EXPORT_PX_PER_PT = EXPORT_DPI / 72.0
# Companion characters next to the ✓ in "(✓)" and "✓∅": smaller than the ✓, so the check
# stays the main sign (centred on it, see ``mark_shapes.COMBO_COMPANIONS``).
COMBO_COMPANION_SCALE = {"(": 0.62, ")": 0.62, "∅": 0.62}
_UNESCAPED_DOLLAR = re.compile(r"(?<!\\)\$")
_TEXT_SIZES_PT = (12.0, 24.0, 48.0, MAX_MARK_SIZE_PT)
"""Font sizes in which texts are set for the preview."""
_PADDING_EM = 0.08
"""Transparent margin around the ink."""
_MEASURING_PX = 200
"""Font size in which `text_line_start` measures letters."""
_MAX_SHAPE_PIXELS = 8_000_000
"""Largest image of a shape or stroke that can be as large as the page."""
_SUPERSAMPLING = 3.0
"""How much finer than shown such a shape is drawn for the preview; scaling it down smooths its edges."""


@dataclass(frozen=True)
class MarkStyle:
    """Everything that determines a mark's pixels (position is not part of it)."""

    annotation_type: str
    content: str
    color_hex: str
    font_size_pt: float
    rotation_deg: float = 0.0
    mirrored: bool = False
    geometry: MarkGeometry | None = None
    text_paper: bool = False
    text_font: str = STANDARD_TEXT_FONT

    @classmethod
    def of_symbol(cls, content: str, color_hex: str, font_size_pt: float) -> "MarkStyle":
        """The symbol ``content`` as a plain click places it (palette, legend)."""
        return cls(MarkKind.SYMBOL.value, content, color_hex, font_size_pt, default_rotation_deg(content))

    @property
    def is_highlight(self) -> bool:
        """True for a highlighter, which multiplies with what lies below it."""
        return is_highlight(self.annotation_type, self.content)

    @classmethod
    def of(cls, annotation: Any) -> "MarkStyle":
        """Style of a ``PdfAnnotation``."""
        return cls(
            annotation_type=str(annotation.annotation_type),
            content=str(annotation.content),
            color_hex=str(annotation.color_hex),
            font_size_pt=float(annotation.font_size),
            rotation_deg=wrap_rotation_deg(annotation.rotation_deg),
            mirrored=bool(annotation.mirrored),
            geometry=annotation.geometry,
            text_paper=bool(annotation.text_paper),
            text_font=annotation.text_font,
        )


@dataclass(frozen=True)
class RenderedMark:
    """A rendered mark: PNG bytes and size; centre = anchor point.

    ``width_px``/``height_px`` are those of the image, i.e. of the upright box around the
    turned mark; ``unturned_px`` is the mark's own width and height before turning.
    """

    png: bytes
    width_px: int
    height_px: int
    unturned_px: tuple[int, int]
    px_per_pt: float

    @property
    def width_pt(self) -> float:
        """Width in PDF points."""
        return self.width_px / self.px_per_pt

    @property
    def height_pt(self) -> float:
        """Height in PDF points."""
        return self.height_px / self.px_per_pt

    @property
    def unturned_pt(self) -> tuple[float, float]:
        """Width and height before turning, in PDF points."""
        return self.unturned_px[0] / self.px_per_pt, self.unturned_px[1] / self.px_per_pt


def render_mark(style: MarkStyle, px_per_pt: float) -> RenderedMark:
    """Render ``style`` at ``px_per_pt`` pixels per PDF point (cached, see module docstring)."""
    scale = max(0.05, round(float(px_per_pt), 2))
    png, size, unturned = _transformed_png(style, scale)
    return RenderedMark(png=png, width_px=size[0], height_px=size[1], unturned_px=unturned, px_per_pt=scale)


def _area_pt(style: MarkStyle) -> float | None:
    """Area of a mark that can be as large as the page (shape or freehand stroke), at least 1; ``None`` for the others."""
    if isinstance(style.geometry, BoxExtent):
        return max(1.0, style.geometry.width_pt * style.geometry.height_pt)
    if isinstance(style.geometry, InkPath):
        width, height = style.geometry.size_pt
        return max(1.0, width * height)
    return None


def export_px_per_pt(style: MarkStyle) -> float:
    """Resolution of a mark in the PDF: 600 dpi, less only for one that would become too large an image."""
    area = _area_pt(style)
    return EXPORT_PX_PER_PT if area is None else min(EXPORT_PX_PER_PT, math.sqrt(_MAX_SHAPE_PIXELS / area))


def render_for_export(annotation: Any) -> RenderedMark:
    """A ``PdfAnnotation`` as it is written into the PDF."""
    style = MarkStyle.of(annotation)
    return render_mark(style, export_px_per_pt(style))


def mark_size_pt(annotation: Any) -> tuple[float, float]:
    """Width and height of a ``PdfAnnotation`` as it is written into the PDF, in points (upright box around the turned mark)."""
    rendered = render_for_export(annotation)
    return rendered.width_pt, rendered.height_pt


def text_line_start(style: MarkStyle, px_per_pt: float) -> tuple[float, float]:
    """Where the first line of a text begins (left, top of the line), from the middle of the unturned text in pixels, y down.

    A text field places its letters from there; the rendered image instead begins at the ink. With
    this point a typed text and the drawn one stand at the same place, whatever letters they have.
    """
    em = style.font_size_pt * EM_PER_FONT_SIZE * px_per_pt
    lettering = text_font(style.text_font)
    font = _font(lettering.paths[0], _MEASURING_PX)
    boxes = [font.getbbox(line) for line in style.content.split("\n")]
    width, height = render_mark(style, px_per_pt).unturned_px
    left, top = min(box[0] for box in boxes) / _MEASURING_PX, boxes[0][1] / _MEASURING_PX
    around = _PADDING_EM + lettering.stroke_em / 2.0
    return -width / 2.0 + (around - left) * em, -height / 2.0 + (around - top) * em


def render_mark_image(style: MarkStyle, px_per_pt: float) -> Image.Image:
    """``render_mark`` as a Pillow image (tests and diagnostics)."""
    return Image.open(io.BytesIO(render_mark(style, px_per_pt).png)).convert("RGBA")


def validate_mark_text(text: str) -> str | None:
    """Why ``text`` would be drawn literally instead of with formulas, or ``None`` if it is fine."""
    count = len(_UNESCAPED_DOLLAR.findall(text))
    if count % 2:
        return "Ungerade Anzahl $-Zeichen: Formeln stehen zwischen zwei $ (ein einzelnes $ als \\$ schreiben)."
    if count == 0:
        return None
    try:
        _render_text(text, (0, 0, 0, 255), 10.0, 1.0, text_font(STANDARD_TEXT_FONT), parse_math=True)
    except Exception as exc:  # matplotlib raises ValueError subclasses for bad mathtext
        return f"Formel kann nicht gesetzt werden: {_mathtext_reason(exc)}"
    return None


def _mathtext_reason(exc: Exception) -> str:
    r"""The telling part of a mathtext error: its last line without parser class and position.

    matplotlib's message is three lines - the expression, a caret, and e.g.
    "ParseFatalException: Unknown symbol: \begin, found '\'  (at char 0), (line:1, col:1)";
    this returns "Unknown symbol: \begin, found '\'".
    """
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    if not lines:
        return type(exc).__name__
    reason = re.sub(r"^\w+(Exception|Error): ", "", lines[-1])
    return re.sub(r"\s*\(at char \d+\).*$", "", reason)


def clear_mark_caches() -> None:
    """Drop both cache stages (tests)."""
    _base_image.cache_clear()
    _transformed_png.cache_clear()


def mark_cache_sizes() -> tuple[int, int]:
    """Current entry counts of stage 1 and stage 2 (tests)."""
    return _base_image.cache_info().currsize, _transformed_png.cache_info().currsize


def _rgba(color_hex: str) -> tuple[int, int, int, int]:
    """``#rrggbb`` as opaque RGBA; an unreadable colour falls back to the default red."""
    try:
        red, green, blue = ImageColor.getrgb(color_hex)[:3]
    except ValueError:
        red, green, blue = ImageColor.getrgb(DEFAULT_MARK_COLOR)
    return red, green, blue, 255


@lru_cache(maxsize=64)
def _font(font_path: str, size_px: int) -> ImageFont.FreeTypeFont:
    """``font_path`` at ``size_px`` (fonts are reused across marks)."""
    return ImageFont.truetype(font_path, max(1, size_px))


def _padding(em: float) -> int:
    """Transparent margin around the ink (keeps antialiased edges and rotation clean)."""
    return max(1, round(_PADDING_EM * em))


def _render_glyph(content: str, color: tuple[int, int, int, int], em: float) -> Image.Image:
    """``content`` in its font (``mark_fonts.font_for_text``), cropped to its ink."""
    font = _font(font_for_text(content or " "), round(em))
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((0, 0), content or " ", font=font)
    pad = _padding(em)
    image = Image.new("RGBA", (max(1, right - left + 2 * pad), max(1, bottom - top + 2 * pad)), TRANSPARENT)
    ImageDraw.Draw(image).text((pad - left, pad - top), content, font=font, fill=color)
    return crop_to_ink(image, pad)


def _lacking_as_formulas(content: str, font: TextFont) -> str:
    """The text with every character ``font`` lacks turned into a formula of its own.

    Beside formulas matplotlib sets the words in one font only, without the others of ``TextFont.paths``;
    formulas have a font that knows all signs.

    GRENZE(ersatzzeichen): until 2026-12-29 such a character was drawn as a box. A PDF written then
    keeps it until its marks change; `STAMP_FORMAT_VERSION` was not raised, or every PDF would be rewritten.
    """
    parts = _UNESCAPED_DOLLAR.split(content)
    parts[::2] = ["".join(f"${char}$" if font.lacks(char) else char for char in words) for words in parts[::2]]
    return "$".join(parts)


def _render_text(
    content: str, color: tuple[int, int, int, int], size_pt: float, px_per_pt: float, font: TextFont, *, parse_math: bool
) -> Image.Image:
    """Comment text via matplotlib (``parse_math`` = formulas between ``$``, see ``formula_source``), cropped to its ink.

    matplotlib is loaded here, at the first comment, not with the module (see module docstring).
    """
    kit = matplotlib_kit()
    if parse_math:
        content = _lacking_as_formulas(mathtext_comment(content), font)
    dpi = 72.0 * px_per_pt
    figure = kit.Figure(dpi=dpi)
    kit.FigureCanvasAgg(figure)
    with kit.matplotlib.rc_context(MATHTEXT_RC):
        paint = tuple(c / 255 for c in color)
        text = figure.text(0, 0, content, color=paint, parse_math=parse_math, fontproperties=font_properties(font.paths, size_pt))
        if font.stroke_em:
            text.set_path_effects(thicker(font.stroke_em * size_pt, paint))
        buffer = io.BytesIO()
        figure.savefig(buffer, format="png", dpi=dpi, transparent=True, bbox_inches="tight", pad_inches=0.05)
    return crop_to_ink(Image.open(buffer).convert("RGBA"), _padding(size_pt * px_per_pt))


def _text_image(content: str, color: tuple[int, int, int, int], size_pt: float, font: TextFont) -> Image.Image:
    """A comment: formulas if the ``$`` are balanced and valid, else the literal text."""
    dollars = len(_UNESCAPED_DOLLAR.findall(content))
    if dollars and dollars % 2 == 0:
        try:
            return _render_text(content, color, size_pt, EXPORT_PX_PER_PT, font, parse_math=True)
        except Exception:
            pass
    literal = content if dollars else content.replace("\\$", "$")
    return _render_text(literal or " ", color, size_pt, EXPORT_PX_PER_PT, font, parse_math=False)


@lru_cache(maxsize=256)
def _base_image(style: MarkStyle) -> Image.Image:
    """Stage 1: the untransformed mark at export resolution, kept (never mutated by callers)."""
    return _drawn_base(style, EXPORT_PX_PER_PT)


def _drawing_px_per_pt(style: MarkStyle, px_per_pt: float) -> float:
    """Resolution in which a mark is drawn before it is scaled to ``px_per_pt``."""
    if _area_pt(style) is None:
        return EXPORT_PX_PER_PT
    return max(px_per_pt, min(export_px_per_pt(style), _SUPERSAMPLING * px_per_pt))


def _drawn_text_size(style: MarkStyle, px_per_pt: float) -> float:
    """Font size in which a text is set for ``px_per_pt``: its own for the export, else the smallest sufficient fixed one."""
    if style.annotation_type != MarkKind.TEXT or px_per_pt >= round(EXPORT_PX_PER_PT, 2):
        return style.font_size_pt
    needed = style.font_size_pt * px_per_pt / EXPORT_PX_PER_PT
    return next((size for size in _TEXT_SIZES_PT if size >= needed), style.font_size_pt)


def _paint(style: MarkStyle) -> tuple[int, int, int, int]:
    """The opaque colour a mark is drawn in; for a highlighter its light tint."""
    return _rgba(highlight_tint(style.color_hex) if style.is_highlight else style.color_hex)


def _in_one_colour(image: Image.Image, color: tuple[int, int, int, int]) -> Image.Image:
    """``image`` with this colour everywhere, also where it is transparent; its transparency stays.

    Transparent pixels are black otherwise. A PDF viewer scales colour and transparency
    separately, so that black would get into the edge: a dark line around the mark, plainest around
    a light highlighter. Every mark has one colour, only a text on a background has two.
    The stamp keeps the colour (`mark_stamps._keep_colours`).
    """
    flat = Image.new("RGBA", image.size, color)
    flat.putalpha(image.getchannel("A"))
    return flat


def _on_paper(image: Image.Image) -> Image.Image:
    """``image`` on the light background of a text, which is as large as the image."""
    paper = Image.new("RGBA", image.size, (*_rgba(PAPER_COLOR)[:3], round(255 * TEXT_PAPER_OPACITY)))
    paper.alpha_composite(image)
    return paper


def _with_light_corners(image: Image.Image) -> Image.Image:
    """A turned text with background: its transparent corners are light instead of black (why: `_in_one_colour`)."""
    empty = image.getchannel("A").point(lambda alpha: 255 if alpha == 0 else 0)
    image.paste((*_rgba(PAPER_COLOR)[:3], 0), mask=empty)
    return image


def _drawn_base(style: MarkStyle, px_per_pt: float) -> Image.Image:
    """Draw the untransformed mark at ``px_per_pt`` (a text always at export resolution)."""
    content, color = style.content, _paint(style)
    if style.annotation_type == MarkKind.TEXT:
        return _text_image(content, color, style.font_size_pt * EM_PER_FONT_SIZE, text_font(style.text_font))
    symbol = SYMBOL_BY_CONTENT.get(content)
    em = max(1.0, symbol_em_pt(symbol, style.font_size_pt) * px_per_pt)
    geometry = geometry_for(style.annotation_type, content, style.font_size_pt, style.geometry)
    if isinstance(geometry, InkPath):
        points = [(x * px_per_pt, y * px_per_pt) for x, y in geometry.points_pt]
        return crop_to_ink(draw_ink(points, stroke_width(em), color), _padding(em))
    if isinstance(geometry, BoxExtent):
        width, height = round(geometry.width_pt * px_per_pt), round(geometry.height_pt * px_per_pt)
        return crop_to_ink(BOX_SHAPES[symbol.key](width, height, stroke_width(em), color), _padding(em))
    if isinstance(geometry, LineExtent):
        # Rounded, so a line of standard length is drawn with exactly the catalog's number of em.
        length_em = round(geometry.length_pt / symbol_em_pt(symbol, style.font_size_pt), 6)
        return crop_to_ink(LINE_SHAPES[symbol.key](em, color, max(0.01, length_em)), _padding(em))
    if symbol is not None and symbol.drawing == "drawn":
        return crop_to_ink(DRAWN_SHAPES[symbol.key](em, color, TEXT_FONT_PATH), _padding(em))
    if symbol is not None and symbol.drawing == "combo":
        # A ✓ inside a combo gets the stand-alone ✓'s size correction; companions stay smaller.
        char_scale = {SYMBOL_BY_KEY["check"].content: SYMBOL_BY_KEY["check"].scale, **COMBO_COMPANION_SCALE}
        return crop_to_ink(draw_combo(content, em, color, font_for_char, char_scale, symbol.combo_gap_em), _padding(em))
    return _render_glyph(content, color, em)


@lru_cache(maxsize=512)
def _transformed_png(style: MarkStyle, px_per_pt: float) -> tuple[bytes, tuple[int, int], tuple[int, int]]:
    """Stage 2: resize to ``px_per_pt``, mirror, then rotate; PNG bytes, image size and size before turning."""
    drawn_size = _drawn_text_size(style, px_per_pt)
    base = replace(style, rotation_deg=0.0, mirrored=False, font_size_pt=drawn_size, text_paper=False)
    drawn_px_per_pt = _drawing_px_per_pt(style, px_per_pt)
    image = _base_image(base) if style.geometry is None else _drawn_base(base, drawn_px_per_pt)
    factor = px_per_pt / drawn_px_per_pt * (style.font_size_pt / drawn_size)
    if not math.isclose(factor, 1.0):
        size = (max(1, round(image.width * factor)), max(1, round(image.height * factor)))
        image = image.resize(size, Image.Resampling.LANCZOS)
    if style.mirrored:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if style.text_paper:
        image = _on_paper(_in_one_colour(image, _paint(style)))  # first the colour: scaling makes it uneven
    unturned = image.size
    image = rotate_ccw(image, wrap_rotation_deg(style.rotation_deg))
    image = _with_light_corners(image) if style.text_paper else _in_one_colour(image, _paint(style))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", compress_level=3)
    return buffer.getvalue(), image.size, unturned


def rotate_ccw(image: Image.Image, rotation_deg: float) -> Image.Image:
    """Rotate counter-clockwise; multiples of 90° are exact transposes, others bicubic with expansion."""
    quarter = {90.0: Image.Transpose.ROTATE_90, 180.0: Image.Transpose.ROTATE_180, 270.0: Image.Transpose.ROTATE_270}
    if rotation_deg == 0.0:
        return image
    if rotation_deg in quarter:
        return image.transpose(quarter[rotation_deg])
    return image.rotate(rotation_deg, resample=Image.Resampling.BICUBIC, expand=True)
