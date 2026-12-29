"""Small pictures of marks and colours, for buttons and lists (PNG bytes, without Tk).

The signs look exactly as on the page, because the same renderer draws them (``mark_renderer``).
"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

from korrektor.core.domain.mark_geometry import InkPath
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle, render_mark_image

PICTURE_BOX_PX = (30, 22)
"""No picture is larger; it is the face of a tile of bw-gui's ``ToolBar`` at 96 DPI."""
_FONT_PT = 14.0
_SWATCH_PX = 18
_SMOOTH = 4


def mark_picture_png(content: str | InkPath, color_hex: str) -> bytes:
    """A symbol's content or a sample stroke in this colour, shrunk to fit ``PICTURE_BOX_PX``."""
    if isinstance(content, InkPath):
        style = MarkStyle(MarkKind.INK.value, "", color_hex, _FONT_PT, geometry=content)
    else:
        style = MarkStyle.of_symbol(content, color_hex, _FONT_PT)
    image = render_mark_image(style, 2.0)
    image.thumbnail(PICTURE_BOX_PX)
    return _png(image)


def letters_png(letters: str, font: str, color_hex: str) -> bytes:
    """Some letters in a font of ``TEXT_FONTS`` and this colour, shrunk to fit ``PICTURE_BOX_PX``."""
    image = render_mark_image(MarkStyle(MarkKind.TEXT.value, letters, color_hex, _FONT_PT, text_font=font), 2.0)
    image.thumbnail(PICTURE_BOX_PX)
    return _png(image)


def swatch_png(color_hex: str) -> bytes:
    """A round spot of this colour, with smooth edges."""
    size = _SWATCH_PX * _SMOOTH
    spot = Image.new("L", (size, size), 0)
    ImageDraw.Draw(spot).ellipse((0, 0, size - 1, size - 1), fill=255)
    image = Image.new("RGBA", (_SWATCH_PX, _SWATCH_PX), color_hex)
    image.putalpha(spot.resize((_SWATCH_PX, _SWATCH_PX), Image.Resampling.LANCZOS))
    return _png(image)


def _png(image: Image.Image) -> bytes:
    """The image as PNG bytes."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
