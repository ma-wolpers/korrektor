"""Scan-Werkstatt: the page list, and what shows a page as new, old or doubled.

One row per page of the shown person, in the Superseite one per position. After a
Nachscan new pages are light blue and say "● neu", a page proposed for deletion
because it is a second scan is reddish and names the page that stays; the same
sign stands as a small label on the page itself. What counts as new is decided by
`core/domain/page_origin.py`, the colours come from bw-gui (`theme_tree_tags`).
"""

from __future__ import annotations

from collections.abc import Iterable

from korrektor.adapters.gui.scan_workshop_texts import NEW_TEXT, OLD_TEXT, page_row, superpage_row
from korrektor.core.domain.scan_page_order import MissingPage

from bw_gui.runtime import treeview_selection, ui
from bw_gui.theming import canvas_fill, canvas_outline_color, canvas_text_fill

_NEW_ROW, _COPY_ROW = "scan_new", "scan_copy"
PAGE_LIST_ROW_COLOURS = {_NEW_ROW: "info_soft", _COPY_ROW: "danger_soft"}
"""Row tag -> bw-gui colour token, for `theme_tree_tags`."""


class MainWindowScanWorkshopListMixin:
    """Fill the page list and draw the label "neu"/"alt" on the page."""

    def _fill_scan_page_list(self) -> None:
        """Rebuild the list for what is shown now and select the current position."""
        session, tree = self._scan_session, self._scan_view.page_tree
        rows = self._superpage_rows() if session.superpage else self._person_rows()
        tree.delete(*tree.get_children())
        for position, (values, tag) in enumerate(rows, start=1):
            iid = tree.insert("", ui.END, values=values, tags=(tag,) if tag else ())
            if position == session.position:
                treeview_selection.set(tree, [iid], notify=True)
                tree.see(iid)

    def _person_rows(self) -> Iterable[tuple[tuple[object, ...], str]]:
        """``(values, colour tag)`` for every page and gap of the shown person."""
        session, pdf = self._scan_session, self._scan_session.current_pdf
        state = session.current_state
        for position, original in enumerate(state.order, start=1):
            edit, kept, new = state.edit_for(original), session.original_of(pdf, original), session.is_new(pdf, original)
            values = page_row(
                position, original if isinstance(original, MissingPage) else state.page_label(original), edit,
                session.slot_number(pdf, original), session.note_for(pdf, original), from_backup=original in state.added,
                copy_of=str(kept or ""), new=new,
            )
            yield values, _COPY_ROW if kept is not None and edit.deleted else _NEW_ROW if new else ""

    def _superpage_rows(self) -> Iterable[tuple[tuple[object, ...], str]]:
        """``(values, colour tag)`` for every position of the Superseite; coloured only where everyone's page is new."""
        session = self._scan_session
        unlocked = [pdf for pdf in session.pdfs if pdf not in session.locked]
        for position in range(1, session.page_count_shown() + 1):
            pages = session.superpage_pages(position)
            gaps = sum(1 for pdf in unlocked if len(session.states[pdf].order) >= position) - len(pages)
            new = sum(session.is_new(pdf, page) for pdf, page in pages)
            values = superpage_row(
                position, [session.states[pdf].edit_for(page) for pdf, page in pages], [session.slot_number(pdf, page) for pdf, page in pages],
                [session.note_for(pdf, page) for pdf, page in pages], gaps, new,
            )
            yield values, _NEW_ROW if new and new == len(pages) else ""

    def _draw_scan_origin(self, left: float, top: float) -> None:
        """Label "● neu"/"alt" in the upper left corner of the shown page, only for a person who got new pages."""
        session, canvas = self._scan_session, self._scan_view.canvas
        if session.superpage or not session.new_pages.get(session.current_pdf):
            return
        new = session.is_new(session.current_pdf, session.current_page)
        text = canvas.create_text(left + 12, top + 9, anchor=ui.NW, text=NEW_TEXT if new else OLD_TEXT, font=("TkDefaultFont", 10, "bold"))
        x0, y0, x1, y1 = canvas.bbox(text)
        box = canvas.create_rectangle(x0 - 6, y0 - 3, x1 + 6, y1 + 3)
        canvas.tag_lower(box, text)
        canvas_fill(canvas, box, token="info_soft" if new else "bg_panel")
        canvas_outline_color(canvas, box, token="border")
        canvas_text_fill(canvas, text, token="fg_primary")
