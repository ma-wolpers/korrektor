"""The label "● neu"/"alt" on a page, the same in Scan-Werkstatt, Zuschnitt and Korrektur.

What counts as new is decided by `core/domain/page_origin.py`, the words are in
`page_origin_texts.py`. The colours come from bw-gui; after a theme switch
`MainWindowThemeMixin` calls `colour_origin_labels` for every canvas that shows labels.
"""

from __future__ import annotations

from typing import Any

from korrektor.adapters.gui.page_origin_texts import NEW_TEXT, OLD_TEXT

from bw_gui.runtime import ui
from bw_gui.theming import canvas_fill, canvas_outline_color, canvas_text_fill

ORIGIN_TAG = "page_origin"
"""Canvas tag of everything the labels consist of."""
_NEW_BOX, _OLD_BOX, _TEXT = "page_origin_new", "page_origin_old", "page_origin_text"


def draw_origin_label(canvas: Any, left: float, top: float, *, new: bool) -> None:
    """Put the label "● neu" or "alt" with its upper left corner at (``left``, ``top``), above everything drawn so far."""
    text = canvas.create_text(
        left + 6, top + 3, anchor=ui.NW, text=NEW_TEXT if new else OLD_TEXT, font=("TkDefaultFont", 10, "bold"), tags=(ORIGIN_TAG, _TEXT)
    )
    x0, y0, x1, y1 = canvas.bbox(text)
    canvas.create_rectangle(x0 - 6, y0 - 3, x1 + 6, y1 + 3, tags=(ORIGIN_TAG, _NEW_BOX if new else _OLD_BOX))
    canvas.tag_raise(text)
    colour_origin_labels(canvas)


def colour_origin_labels(canvas: Any) -> None:
    """Give every label on ``canvas`` the colours of the current theme."""
    for tag, token in ((_NEW_BOX, "info_soft"), (_OLD_BOX, "bg_panel")):
        for box in canvas.find_withtag(tag):
            canvas_fill(canvas, box, token=token)
            canvas_outline_color(canvas, box, token="border")
    for text in canvas.find_withtag(_TEXT):
        canvas_text_fill(canvas, text, token="fg_primary")
