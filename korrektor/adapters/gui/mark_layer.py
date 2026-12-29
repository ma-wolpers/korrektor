"""The marks on the correction canvas: one image per mark, where it lies, and which one is under the pointer.

`MarkLayer` owns everything the canvas holds of a mark: the image item, the ``PhotoImage`` Tk
needs a reference to, and the mark's box in canvas pixels. It knows neither the exam nor
regions; the window says what to show where (`MainWindowCorrectionMarkViewMixin`).

Whoever empties the canvas empties the layer too (`_clear_correction_canvas`): the layer finds
marks by their remembered boxes, not by asking Tk which item is under the pointer. Tk would
answer with the upright rectangle around a turned image, so a slanted line would cover
everything beside it.

**Highlighters** lie below all other marks and multiply with the page and with each other, as in
the PDF. The layer computes that itself (`_lay_highlights`), whenever one of them or one below
it changed; ``pages`` holds the page images it needs.
"""

from __future__ import annotations

import base64
import io
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from PIL import Image

from korrektor.core.domain.mark_bounds import Box, box_around, boxes_touch
from korrektor.core.domain.mark_geometry import BoxExtent, InkPath, LineExtent
from korrektor.core.domain.mark_hit import is_hit
from korrektor.infrastructure.rendering.mark_blend import PageImages, multiplied
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle, RenderedMark, render_mark

from bw_gui.contracts.oriented_box import OrientedBox
from bw_gui.runtime import ui

HIT_MARGIN_PX = 2.0
"""How far beside a mark's box a click still hits it."""
RIM_PX = 5.0
"""How far inside its edge a frame, circle or highlighter, and how far beside its line a freehand stroke is still hit."""

Point = tuple[float, float]


@dataclass(slots=True)
class _Blend:
    """A highlighter: its own image, and the same laid over what is below it; ``area`` = where it lies (canvas)."""

    drawn: Image.Image
    area: Box
    laid: Image.Image


@dataclass(slots=True)
class _ShownMark:
    """One mark on the canvas; ``blend`` only for a highlighter."""

    item: int
    look: tuple[MarkStyle, float]
    box: OrientedBox
    photo: Any = None
    blend: _Blend | None = field(default=None)


class MarkLayer:
    """The mark images of one canvas; later shown marks lie on top (`mark_order.bottom_to_top`)."""

    def __init__(self, canvas: Any) -> None:
        """Start empty on ``canvas``."""
        self._canvas = canvas
        self._shown: dict[str, _ShownMark] = {}
        self.pages = PageImages()

    def __contains__(self, mark_id: object) -> bool:
        """True if the mark is on the canvas."""
        return mark_id in self._shown

    @property
    def items(self) -> dict[str, int]:
        """Canvas item of every shown mark, bottom to top (a copy)."""
        return {mark_id: shown.item for mark_id, shown in self._shown.items()}

    def show(self, mark_id: str, style: MarkStyle, centre: Point, px_per_pt: float) -> None:
        """Draw the mark with its centre at ``centre`` (canvas pixels), or change the one already shown.

        Same pixels as the PDF stamp (`render_mark`). An already shown mark keeps its place in
        the stack, and a mark that only moved is not drawn again. New marks must come in the
        order `bottom_to_top` gives.
        """
        shown = self._shown.get(mark_id)
        look = (style, px_per_pt)
        rendered = None if shown is not None and shown.look == look else render_mark(style, px_per_pt)
        if shown is None:
            shown = _ShownMark(self._canvas.create_image(*centre, anchor=ui.CENTER), look, OrientedBox(*centre, 0.0, 0.0))
            self._shown[mark_id] = shown
        if rendered is not None:
            shown.look, shown.box = look, _box(style, rendered, px_per_pt, centre)
        else:
            shown.box = OrientedBox(*centre, shown.box.width, shown.box.height, shown.box.angle_deg)
        if style.is_highlight:
            self._place_highlight(mark_id, shown, rendered, centre)
            return
        self._canvas.coords(shown.item, *centre)
        if rendered is not None:
            self._show_image(shown, rendered.png)

    def _show_image(self, shown: _ShownMark, png: bytes) -> None:
        """Give the canvas item this picture."""
        shown.photo = ui.PhotoImage(master=self._canvas, data=base64.b64encode(png).decode("ascii"), format="png")
        self._canvas.itemconfigure(shown.item, image=shown.photo)

    def _place_highlight(self, mark_id: str, shown: _ShownMark, rendered: RenderedMark | None, centre: Point) -> None:
        """Put a highlighter on whole pixels, so its picture of the page lies exactly over the page, and blend it."""
        drawn = shown.blend.drawn if rendered is None else Image.open(io.BytesIO(rendered.png)).convert("RGBA")
        left, top, _right, _bottom = box_around(*centre, drawn.size)
        left, top = round(left), round(top)
        before = [] if shown.blend is None else [shown.blend.area]
        shown.blend = _Blend(drawn, (left, top, left + drawn.width, top + drawn.height), drawn)
        self._canvas.itemconfigure(shown.item, anchor=ui.NW)
        self._canvas.coords(shown.item, left, top)
        self._lay_highlights(mark_id, before)

    def _lay_highlights(self, first: str, changed: list[Box]) -> None:
        """Blend the highlighter ``first`` anew, and every one above it that touches something changed.

        Args:
            first: The lowest highlighter that changed.
            changed: Areas in which something else changed, e.g. where it lay before.
        """
        below: list[_Blend] = []
        reached = False
        for mark_id, shown in self._shown.items():
            blend = shown.blend
            if blend is None:
                continue
            reached = reached or mark_id == first
            if mark_id == first or (reached and any(boxes_touch(blend.area, area) for area in changed)):
                self._blend(shown, blend, below)
                changed = [*changed, blend.area]
            below.append(blend)

    def _blend(self, shown: _ShownMark, blend: _Blend, below: list[_Blend]) -> None:
        """Multiply one highlighter with the page and the highlighters ``below`` it, and show the result."""
        left, top = int(blend.area[0]), int(blend.area[1])
        backdrop = self.pages.patch(left, top, blend.drawn.size)
        for other in below:
            if boxes_touch(other.area, blend.area):
                backdrop.paste(other.laid, (int(other.area[0]) - left, int(other.area[1]) - top), other.laid)
        blend.laid = multiplied(blend.drawn, backdrop)
        buffer = io.BytesIO()
        blend.laid.save(buffer, format="PNG", compress_level=1)
        self._show_image(shown, buffer.getvalue())

    def box(self, mark_id: str) -> OrientedBox | None:
        """Where the mark lies: its unturned size around its centre, turned (canvas pixels); ``None`` if not shown."""
        shown = self._shown.get(mark_id)
        return shown.box if shown is not None else None

    def raise_marks(self, mark_ids: Iterable[str]) -> None:
        """Lay these marks on top of the others of their kind; ids that are not shown are ignored.

        A highlighter stays below every other mark, it only comes before the other highlighters.
        """
        raised = [mark_id for mark_id in mark_ids if mark_id in self._shown]
        if not raised:
            return
        for mark_id in raised:
            self._shown[mark_id] = self._shown.pop(mark_id)
        self._shown = dict(sorted(self._shown.items(), key=lambda entry: entry[1].blend is None))
        for shown in self._shown.values():
            self._canvas.tag_raise(shown.item)
        areas = [self._shown[mark_id].blend.area for mark_id in raised if self._shown[mark_id].blend is not None]
        if areas:
            self._lay_highlights(next(iter(self._shown)), areas)

    def mark_at(self, x: float, y: float) -> str | None:
        """The topmost mark a click at this canvas position means (`mark_hit.is_hit`), or ``None``."""
        for mark_id, shown in reversed(self._shown.items()):
            (style, scale), box = shown.look, shown.box
            place, size = box.to_local(x, y), (box.width, box.height)
            stroke = _stroke(style, scale)
            if is_hit(style.annotation_type, style.content, place, size, margin=HIT_MARGIN_PX, rim=RIM_PX, stroke=stroke):
                return mark_id
        return None

    def marks_in(self, area: Box) -> list[str]:
        """The marks that lie as a whole between two opposite corners (canvas), bottom to top.

        As a whole, so that a large frame around the area is not selected with what is in it.
        """
        x0, x1, y0, y1 = *sorted((area[0], area[2])), *sorted((area[1], area[3]))
        inside = []
        for mark_id, shown in self._shown.items():
            left, top, right, bottom = shown.box.bounds()
            if x0 <= left and right <= x1 and y0 <= top and bottom <= y1:
                inside.append(mark_id)
        return inside

    def clear(self) -> None:
        """Take every mark off the canvas (the page images stay)."""
        for shown in self._shown.values():
            self._canvas.delete(shown.item)
        self._shown.clear()


def _stroke(style: MarkStyle, px_per_pt: float) -> list[Point]:
    """The points of a freehand stroke in canvas pixels along the mark's box, mirrored if the mark is; else nothing."""
    if not isinstance(style.geometry, InkPath):
        return []
    side = -px_per_pt if style.mirrored else px_per_pt
    return [(x * side, y * px_per_pt) for x, y in style.geometry.points_pt]


def _box(style: MarkStyle, rendered: RenderedMark, px_per_pt: float, centre: Point) -> OrientedBox:
    """The mark's own box; where it has an extent that one, without the transparent margin of the image."""
    width, height = rendered.unturned_px
    if isinstance(style.geometry, LineExtent):
        width = style.geometry.length_pt * px_per_pt
    elif isinstance(style.geometry, BoxExtent):
        width, height = style.geometry.width_pt * px_per_pt, style.geometry.height_pt * px_per_pt
    elif isinstance(style.geometry, InkPath):  # a level stroke has no height, but a box to be scaled needs one
        width, height = (max(1.0, side * px_per_pt) for side in style.geometry.size_pt)
    return OrientedBox(*centre, float(width), float(height), style.rotation_deg)
