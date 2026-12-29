"""The marks on the correction canvas: one image per mark, where it lies, and which one is under the pointer.

`MarkLayer` owns everything the canvas holds of a mark: the image item, the ``PhotoImage`` Tk
needs a reference to, and the mark's box in canvas pixels. It knows neither the exam nor
regions; the window says what to show where (`MainWindowCorrectionMarkViewMixin`).

Whoever empties the canvas empties the layer too (`_clear_correction_canvas`): the layer finds
marks by their remembered boxes, not by asking Tk which item is under the pointer. Tk would
answer with the upright rectangle around a turned image, so a slanted line would cover
everything beside it.
"""

from __future__ import annotations

import base64
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from korrektor.core.domain.mark_geometry import LineExtent
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle, render_mark

from bw_gui.contracts.oriented_box import OrientedBox
from bw_gui.runtime import ui

HIT_MARGIN_PX = 2.0
"""How far beside a mark's box a click still hits it."""

Point = tuple[float, float]


@dataclass(slots=True)
class _ShownMark:
    """One mark on the canvas."""

    item: int
    photo: Any
    look: tuple[MarkStyle, float]
    box: OrientedBox


class MarkLayer:
    """The mark images of one canvas; later shown marks lie on top."""

    def __init__(self, canvas: Any) -> None:
        """Start empty on ``canvas``."""
        self._canvas = canvas
        self._shown: dict[str, _ShownMark] = {}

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
        the stack, and a mark that only moved is not drawn again.
        """
        shown = self._shown.get(mark_id)
        look = (style, px_per_pt)
        if shown is not None and shown.look == look:
            self._canvas.coords(shown.item, *centre)
            shown.box = OrientedBox(*centre, shown.box.width, shown.box.height, shown.box.angle_deg)
            return
        rendered = render_mark(style, px_per_pt)
        photo = ui.PhotoImage(master=self._canvas, data=base64.b64encode(rendered.png).decode("ascii"), format="png")
        width, height = rendered.unturned_px
        if isinstance(style.geometry, LineExtent):
            width = style.geometry.length_pt * px_per_pt  # its real ends, without the image's transparent margin
        box = OrientedBox(*centre, float(width), float(height), style.rotation_deg)
        if shown is None:
            item = self._canvas.create_image(*centre, image=photo, anchor=ui.CENTER)
        else:
            item = shown.item
            self._canvas.coords(item, *centre)
            self._canvas.itemconfigure(item, image=photo)
        self._shown[mark_id] = _ShownMark(item, photo, look, box)

    def box(self, mark_id: str) -> OrientedBox | None:
        """Where the mark lies: its unturned size around its centre, turned (canvas pixels); ``None`` if not shown."""
        shown = self._shown.get(mark_id)
        return shown.box if shown is not None else None

    def raise_marks(self, mark_ids: Iterable[str]) -> None:
        """Lay these marks on top of the others (ids that are not shown are ignored)."""
        for mark_id in mark_ids:
            shown = self._shown.pop(mark_id, None)
            if shown is not None:
                self._shown[mark_id] = shown
                self._canvas.tag_raise(shown.item)

    def mark_at(self, x: float, y: float) -> str | None:
        """The topmost mark at a canvas position (`HIT_MARGIN_PX` around its turned box), or ``None``."""
        for mark_id, shown in reversed(self._shown.items()):
            if shown.box.contains(x, y, HIT_MARGIN_PX):
                return mark_id
        return None

    def clear(self) -> None:
        """Take every mark off the canvas."""
        for shown in self._shown.values():
            self._canvas.delete(shown.item)
        self._shown.clear()
