from __future__ import annotations

from pathlib import Path

import fitz

from korrektor.adapters.gui.pixmap_photo import photo_from_pixmap
from korrektor.adapters.gui.scan_workshop_texts import (
    MOVE_PROBLEM_TEXTS,
    NO_SLOT_KEY,
    POINTS_PER_CM,
    format_cm,
    missing_page_text,
    page_row,
    scale_text,
    slot_assigned_text,
    slot_choices,
    slot_scope_text,
)
from korrektor.core.domain.scan_page_order import MissingPage
from korrektor.infrastructure.pdf.page_editing import render_edited_page, source_transform

from bw_gui.contracts.events import EventResult
from bw_gui.runtime import treeview_selection, ui

_CROSSHAIR_COLOR = "#e11d48"
_GAP_COLOR = "#6b7280"


def parse_rotation_input(text: str) -> float | None:
    """Degree/shift field input -> number: accepts "3,5", "3.5", "-2°", "0,5 cm", " 1 "; empty = 0; ``None`` if invalid."""
    cleaned = text.strip().replace("°", "").replace("cm", "").replace(",", ".").strip()
    if not cleaned:
        return 0.0
    try:
        return float(cleaned)
    except ValueError:
        return None


class MainWindowScanWorkshopViewMixin:
    """Scan-Werkstatt rendering and actions (keys arrive via the central shortcuts and the dispatcher).

    The preview is rendered by `render_edited_page` - the same function that
    writes the result - fitted into the canvas. The crosshair is two lines
    across the page at the session's fraction; it stays where it was clicked
    across pages and persons. Deleted pages stay visible, greyed out.
    """

    # --- rendering -------------------------------------------------------------------

    def _scan_document(self, pdf: str) -> fitz.Document:
        """The current *on-disk* PDF from the shared document cache (re-read automatically after apply/undo swapped it)."""
        return self._pdf_documents.document(Path(self._current_exam.folder_path) / pdf)

    def _scan_page_source(self, pdf: str, page: int) -> tuple[fitz.Document, int]:
        """Document and page number in it for a page of the session: the person's PDF, or a backup for a page brought back."""
        source = self._scan_session.states[pdf].added.get(page)
        return (self._scan_document(pdf), page) if source is None else (self._pdf_documents.document(source.path), source.page_number)

    def _schedule_scan_render(self) -> None:
        """Debounced re-render (120 ms) for canvas resizes, so dragging the window edge does not render per pixel."""
        view = self._scan_view
        if view is None or self._scan_session is None:
            return
        if view.pending_render is not None:
            view.canvas.after_cancel(view.pending_render)
        view.pending_render = view.canvas.after(120, self._render_scan_workshop)

    def _scan_canvas_inner(self) -> tuple[int, int]:
        """Usable canvas size (Tk scrolls the interior only, so highlight and border are subtracted)."""
        canvas = self._scan_view.canvas
        inset = 2 * (int(canvas.cget("highlightthickness")) + int(canvas.cget("borderwidth")))
        return max(int(canvas.winfo_width()) - inset, 200), max(int(canvas.winfo_height()) - inset, 200)

    def _scan_display_scale(self, width: float, height: float) -> float:
        """Pixels per point for a page of ``width``×``height`` points: fitted into the canvas × the view's zoom."""
        canvas_width, canvas_height = self._scan_canvas_inner()
        return max(0.05, min((canvas_width - 16) / width, (canvas_height - 16) / height)) * self._scan_view.zoom_percent / 100

    def _render_scan_workshop(self) -> None:
        """Render the current page exactly as it will be written (same transform), or the Superseite overlay; crosshair, labels.

        Scale = page fitted into the canvas × the view's zoom level; a page
        bigger than the canvas sets the scroll region (canvas coordinates,
        see `_on_scan_canvas_click`), a smaller one is centred horizontally.
        """
        session, view = self._scan_session, self._scan_view
        if session is None or view is None or self._current_exam is None:
            return
        if view.pending_render is not None:
            view.canvas.after_cancel(view.pending_render)
        view.pending_render = None
        view.superpage_button.configure(text="Einzelseite" if session.superpage else "Superseite")
        view.canvas.delete("all")
        if session.superpage:
            shown = self._scan_super_image(self._scan_display_scale)
            if shown is not None:
                self._show_scan_pixmap(*shown)
            elif session.shows_missing_page():
                self._show_scan_gap()
            self._refresh_scan_labels()
            return
        if session.shows_missing_page():
            self._show_scan_gap()
            self._refresh_scan_labels()
            return
        pdf, page, edit = session.current_pdf, session.current_page, session.current_edit
        try:
            document, number = self._scan_page_source(pdf, page)
            pix = render_edited_page(document, number, edit, self._scan_display_scale(*source_transform(document, number, edit).target_size))
        except Exception as exc:
            view.info_var.set(f"{session.display_names[pdf]}: Seite kann nicht dargestellt werden ({exc})")
            return
        self._show_scan_pixmap(pix, edit.deleted)
        self._refresh_scan_labels()

    def _show_scan_gap(self) -> None:
        """Instead of a page: say that it is missing in the scan (nothing to click, turn or scroll)."""
        session, view = self._scan_session, self._scan_view
        width, height = self._scan_canvas_inner()
        view.photo, view.image_box, view.scroll_size = None, (0.0, 0.0, 1.0, 1.0), (1.0, 1.0)
        view.canvas.configure(scrollregion=(0, 0, 1, 1))
        view.canvas.create_text(
            width / 2, height / 2, text=missing_page_text(session.position, for_everyone=session.superpage),
            fill=_GAP_COLOR, font=("TkDefaultFont", 20, "bold"),
        )

    def _show_scan_pixmap(self, pix: fitz.Pixmap, deleted: bool) -> None:
        """Place a page image on the canvas (centred, scroll region, greyed when deleted) and draw the crosshair over it."""
        view, canvas = self._scan_view, self._scan_view.canvas
        canvas_width, _ = self._scan_canvas_inner()
        view.photo = photo_from_pixmap(self.tk_root, pix)
        left = max(8.0, (canvas_width - pix.width) / 2)
        top = 8.0
        view.image_box = (left, top, float(pix.width), float(pix.height))
        view.scroll_size = (left + pix.width + 8, top + pix.height + 8)  # smaller than the canvas = nothing to scroll
        canvas.configure(scrollregion=(0, 0, *view.scroll_size))
        canvas.create_image(left, top, anchor=ui.NW, image=view.photo)
        if deleted:
            canvas.create_rectangle(left, top, left + pix.width, top + pix.height, fill="#808080", stipple="gray50", outline="")
            canvas.create_text(left + pix.width / 2, top + pix.height / 2, text="wird gelöscht", fill="#b91c1c", font=("TkDefaultFont", 20, "bold"))
        fraction_x, fraction_y = self._scan_session.crosshair
        x, y = left + fraction_x * pix.width, top + fraction_y * pix.height
        canvas.create_line(left, y, left + pix.width, y, fill=_CROSSHAIR_COLOR, width=1)
        canvas.create_line(x, top, x, top + pix.height, fill=_CROSSHAIR_COLOR, width=1)

    def _scan_field_values(self) -> tuple[float | None, float | None, float | None]:
        """Rotation, x and y shift (points) the fields show: the current page's, in the Superseite the common value or ``None``."""
        session = self._scan_session
        if not session.superpage:
            edit = session.current_edit
            return edit.rotation_deg, edit.offset_x_pt, edit.offset_y_pt
        return (
            session.target_common(lambda edit: edit.rotation_deg),
            session.target_common(lambda edit: edit.offset_x_pt),
            session.target_common(lambda edit: edit.offset_y_pt),
        )

    def _scan_field_texts(self) -> tuple[str, str, str]:
        """`_scan_field_values` as the fields show them (rounded; "" for "verschieden").

        A field that still shows this text was not changed. Its *number* may
        differ from the exact value because of the rounding, so comparing
        numbers alone would shift the page a little on every focus loss.
        """
        rotation, shift_x, shift_y = self._scan_field_values()
        return "" if rotation is None else f"{rotation:g}", *("" if shift is None else format_cm(shift) for shift in (shift_x, shift_y))

    def _refresh_scan_labels(self) -> None:
        """Update info line, pending counter, delete-button text, fields (without re-triggering their flush) and the page list."""
        session, view = self._scan_session, self._scan_view
        rotation, shift_x, shift_y = self._scan_field_values()
        edits = session.target_edits()
        restore = bool(edits) and all(edit.deleted for edit in edits)
        view.delete_button.configure(text="Lücke entfernen" if session.shows_missing_page() else "Wiederherstellen" if restore else "Seite löschen")
        view.suppress_degree = True
        try:
            for variable, text in zip((view.degree_var, view.shift_x_var, view.shift_y_var), self._scan_field_texts()):
                variable.set(text)
        finally:
            view.suppress_degree = False
        view.degree_hint_var.set("verschieden - Eingabe gilt für alle" if session.superpage and None in (rotation, shift_x, shift_y) else "")
        self._refresh_scan_slot_dropdown()
        changed = session.changed_pdfs()
        view.pending_var.set(f"Offene Änderungen: {len(changed)} Person(en)" if changed else "Keine offenen Änderungen")
        info = self._refresh_superpage_labels() if session.superpage else self._refresh_single_page_labels()
        if view.zoom_percent != 100:
            info += f" · Zoom {view.zoom_percent} %"
        if session.review_count():
            info += f" · Auto-Justierung: {session.review_count()} Seite(n) prüfen"
        view.info_var.set(info)

    def _refresh_scan_slot_dropdown(self) -> None:
        """Show the page's Grundseite in the selection; empty and disabled where it cannot be changed (`can_assign_slot`)."""
        session, dropdown = self._scan_session, self._scan_view.slot_dropdown
        choices = slot_choices(session.slot_order) if session.can_assign_slot() else []
        slot = session.slot_at(session.current_pdf, session.current_page) if choices else None
        dropdown.set_items(choices, NO_SLOT_KEY if slot is None else slot)

    def _on_scan_slot_picked(self, key) -> None:
        """Selection "Grundseite": give the shown page to that Grundseite, or to none (edits then change only this page)."""
        if not self._scan_active():
            return
        session = self._scan_session
        displaced = session.assign_slot(None if key == NO_SLOT_KEY else key)
        if displaced is not None and not isinstance(displaced, MissingPage):
            displaced = session.current_state.page_label(displaced)
        self._render_scan_workshop()
        number = session.slot_number(session.current_pdf, session.current_page)
        self._status_var.set(slot_assigned_text(number, displaced))

    def _refresh_single_page_labels(self) -> str:
        """Page list of the current person; returns the info text of the single-page view."""
        session, view = self._scan_session, self._scan_view
        state, edit = session.current_state, session.current_edit
        info = f"{session.display_names[session.current_pdf]} ({session.student_index + 1}/{len(session.pdfs)}) · Seite {session.position}/{len(state.order)} "
        info += "fehlt im Scan" if session.shows_missing_page() else f"(Original {state.page_label(session.current_page)}) · Drehung {edit.rotation_deg:+.1f}°"
        slot = session.slot_number(session.current_pdf, session.current_page)
        if slot is not None:
            info += f" · {slot_scope_text(slot, len(session.target_edits()))}"
        if edit.is_shifted:
            info += f" · Verschiebung {edit.offset_x_pt / POINTS_PER_CM:+.1f}/{edit.offset_y_pt / POINTS_PER_CM:+.1f} cm"
        if edit.is_scaled:
            info += f" · {scale_text(edit)}"
        if edit.deleted:
            info += " · wird gelöscht"
        if session.is_current_locked():
            info += f" · gesperrt: {session.locked[session.current_pdf]}"
        tree = view.page_tree
        tree.delete(*tree.get_children())
        pdf = session.current_pdf
        for position, original in enumerate(state.order, start=1):
            iid = tree.insert("", ui.END, values=page_row(
                position, original if isinstance(original, MissingPage) else state.page_label(original), state.edit_for(original),
                session.slot_number(pdf, original), session.note_for(pdf, original), from_backup=original in state.added,
                copy_of=str(session.original_of(pdf, original) or ""),
            ))
            if position == session.position:
                treeview_selection.set(tree, [iid], notify=True)
                tree.see(iid)
        return info

    # --- actions (buttons, keys) -----------------------------------------------------

    def _scan_active(self) -> bool:
        """True while the Scan-Werkstatt view is shown with a session and no Auto-Justierung runs (guards every edit and key)."""
        return self._active_view == "scan_workshop" and self._scan_session is not None and not self._scan_auto_running()

    def _scan_after(self, changed: bool, locked_message: bool = False) -> None:
        """Re-render after a successful session change (Superseite: debounced, many pages); explain a refused edit of a locked person."""
        if changed:
            (self._schedule_scan_render if self._scan_session.superpage else self._render_scan_workshop)()
        elif locked_message and not self._scan_session.superpage and self._scan_session.is_current_locked():
            self._status_var.set(f"Scan-Werkstatt: gesperrt: {self._scan_session.locked[self._scan_session.current_pdf]}")
        elif locked_message and self._scan_session.shows_missing_page():
            self._status_var.set("Diese Seite fehlt im Scan - hier gibt es nichts zu bearbeiten")

    def _scan_go_student(self, delta: int) -> None:
        """←/→ and buttons: previous/next person; page position is kept where possible."""
        if self._scan_active():
            self._scan_after(self._scan_session.go_student(delta))

    def _scan_go_page(self, delta: int) -> None:
        """↑/↓ and buttons: previous/next page position of the current person."""
        if self._scan_active():
            self._scan_after(self._scan_session.go_page(delta))

    def _scan_move_page(self, delta: int) -> None:
        """Strg+↑/↓ and buttons: move the current page one position up/down (a Grundseite for everyone); it stays selected."""
        if not self._scan_active():
            return
        session = self._scan_session
        problem = session.move_problem(delta)
        self._scan_after(session.move_page(delta), locked_message=True)
        if problem is not None and session.superpage:
            self._status_var.set(MOVE_PROBLEM_TEXTS[problem])

    def _scan_toggle_delete(self) -> None:
        """Entf and button: mark the current page as deleted, or restore it."""
        if self._scan_active():
            self._scan_after(self._scan_session.toggle_delete(), locked_message=True)

    def _scan_insert_missing(self):
        """Einfg and button "Fehlende Seite": enter a gap before the shown page; ``HANDLED`` only when handled."""
        if not self._scan_active():
            return None
        session = self._scan_session
        inserted = session.insert_missing()
        self._scan_after(inserted, locked_message=True)
        if inserted:
            self._status_var.set(f"{session.display_names[session.current_pdf]}: Seite {session.position} als fehlend eingetragen (Entf nimmt die Lücke zurück)")
        elif session.superpage:
            self._status_var.set("Fehlende Seiten bitte in der Einzelseite bei der Person eintragen")
        return EventResult.HANDLED

    def _scan_rotate_key(self, direction: int):
        """Strg+←/→ and the ↺/↻ buttons: rotate by the configured step; ``HANDLED`` only when handled."""
        if not self._scan_active():
            return None
        self._scan_after(self._scan_session.rotate_by(direction * self._scan_rotation_step_deg), locked_message=True)
        return EventResult.HANDLED

    def _scan_shift_key(self, dx_steps: int, dy_steps: int):
        """Strg+Shift+Pfeile and the buttons: move the content by the configured step (cm); ``HANDLED`` only when handled."""
        if not self._scan_active():
            return None
        step = self._scan_shift_step_cm * POINTS_PER_CM
        self._scan_after(self._scan_session.shift_by(dx_steps * step, dy_steps * step), locked_message=True)
        return EventResult.HANDLED

    def _scan_reset_position_key(self):
        """Alt+0 and the button "Urposition": undo rotation and shift of the page (and its Grundseite); ``HANDLED`` only when handled."""
        if not self._scan_active():
            return None
        self._scan_after(self._scan_session.reset_position(), locked_message=True)
        return EventResult.HANDLED

    def _on_shift_arrow_key(self, direction: int, event):
        """Shift+←/→: 90° in the Scan-Werkstatt; elsewhere, or while typing in a field, the plain ←/→ behaviour."""
        if self._scan_active() and not self._is_editable_widget(self.root.focus_get()):
            return self._scan_rotate_quarter_key(direction)
        return (self._on_right_key if direction > 0 else self._on_left_key)(event)

    def _on_scan_shift_typed(self, _event=None) -> None:
        """Typing in a shift field flushes 600 ms after the last key (like the degree field)."""
        view = self._scan_view
        if view is None or view.suppress_degree:
            return
        if view.shift_flush is not None:
            view.canvas.after_cancel(view.shift_flush)
        view.shift_flush = view.canvas.after(600, self._flush_scan_shift)

    def _flush_scan_shift(self) -> None:
        """Apply the typed x/y shift in cm (after the delay, on Enter or focus-out); invalid input only shows a hint."""
        view, session = self._scan_view, self._scan_session
        if view is None or session is None:
            return
        if view.shift_flush is not None:
            view.canvas.after_cancel(view.shift_flush)
            view.shift_flush = None
        typed = []
        for text, shown_text, shown in zip((view.shift_x_var.get(), view.shift_y_var.get()), self._scan_field_texts()[1:], self._scan_field_values()[1:]):
            if text.strip() == shown_text:  # not touched (Superseite "verschieden", left empty: keep everyone's value)
                typed.append(None)
                continue
            value = parse_rotation_input(text)
            if value is None:
                view.degree_hint_var.set("Ungültige Verschiebung (cm)")
                return
            point = value * POINTS_PER_CM
            typed.append(point if shown is None or abs(point - shown) > 1e-6 else None)
        if typed != [None, None]:
            self._scan_after(session.set_offset(*typed), locked_message=True)

    def _scan_rotate_quarter_key(self, direction: int):
        """Shift+←/→ and the 90° buttons: quarter turn; ``HANDLED`` only when handled."""
        if not self._scan_active():
            return None
        self._scan_after(self._scan_session.rotate_quarter(direction), locked_message=True)
        return EventResult.HANDLED

    def _on_scan_canvas_click(self, event) -> None:
        """Click on the page: move the crosshair there (it stays for all pages and persons); window -> canvas coordinates when zoomed/scrolled."""
        view, session = self._scan_view, self._scan_session
        if session is None:
            return
        left, top, width, height = view.image_box
        x, y = float(view.canvas.canvasx(event.x)), float(view.canvas.canvasy(event.y))
        if left <= x <= left + width and top <= y <= top + height:
            session.set_crosshair((x - left) / width, (y - top) / height)
            self._render_scan_workshop()

    def _on_scan_page_selected(self, _event=None) -> None:
        """Selecting a row in the page list jumps to that position (ignored while the list is rebuilt for the same position)."""
        session, view = self._scan_session, self._scan_view
        if session is None:
            return
        selection = view.page_tree.selection()
        if not selection:
            return
        position = view.page_tree.index(selection[0]) + 1
        if position != session.position:
            session.position = position
            self._render_scan_workshop()

    def _on_scan_degree_typed(self, _event=None) -> None:
        """Typing in the degree field flushes 600 ms after the last key (no live render per keystroke)."""
        view = self._scan_view
        if view is None or view.suppress_degree:
            return
        if view.degree_flush is not None:
            view.degree_entry.after_cancel(view.degree_flush)
        view.degree_flush = view.degree_entry.after(600, self._flush_scan_degree)

    def _flush_scan_degree(self) -> None:
        """Apply the typed degree value (after the delay, on Enter or focus-out); invalid input only shows a hint."""
        view, session = self._scan_view, self._scan_session
        if view is None or session is None:
            return
        if view.degree_flush is not None:
            view.degree_entry.after_cancel(view.degree_flush)
            view.degree_flush = None
        shown = self._scan_field_values()[0]
        if view.degree_var.get().strip() == self._scan_field_texts()[0]:  # not touched (or "verschieden", left empty)
            return
        value = parse_rotation_input(view.degree_var.get())
        if value is None:
            view.degree_hint_var.set("Ungültige Gradzahl")
            return
        if shown is None or abs(value - shown) > 1e-9:
            self._scan_after(session.set_rotation(value), locked_message=True)
