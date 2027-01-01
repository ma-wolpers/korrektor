from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from korrektor.adapters.gui.dialog_services import choicedialog, messagebox
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.local_keys import ENTER, bind_widget_keys
from korrektor.adapters.gui.main_window_scan_workshop_list import PAGE_LIST_ROW_COLOURS
from korrektor.adapters.gui.nav_dropdown import NavDropdown
from korrektor.adapters.gui.scan_workshop_texts import PAGE_LIST_COLUMNS, moved_score_lines, scan_key_help_text
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.adapters.gui.zuschnitt_drafts import LOST_DRAFTS_TEXT
from bw_gui.dialogs import ChoiceOption
from bw_gui.theming import set_button_icon, theme_canvas, theme_tree_tags

from bw_gui.widgets import Switch
from bw_gui.runtime import bind_click, bind_wheel, on_focus_change, on_key, on_resize, on_treeview_select, ui, widgets

_MAX_LISTED = 15


@dataclass
class ScanWorkshopView:
    """Widgets of the Scan-Werkstatt view (built once with the main window)."""

    info_var: Any
    pending_var: Any
    key_help_var: Any
    degree_var: Any
    degree_hint_var: Any
    degree_entry: Any
    shift_x_var: Any
    shift_y_var: Any
    shift_entries: Any
    canvas: Any
    page_tree: Any
    delete_button: Any
    superpage_button: Any
    auto_button: Any
    only_new_var: Any
    only_new_switch: Any
    slot_dropdown: NavDropdown
    photo: Any = None
    image_box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
    scroll_size: tuple[float, float] = (1.0, 1.0)
    zoom_percent: int = 100
    pending_render: str | None = None
    degree_flush: str | None = None
    shift_flush: str | None = None
    suppress_degree: bool = False
    super_cache: OrderedDict = field(default_factory=OrderedDict)
    """Superseite rasters ``(pdf, page, scale) -> (raster, w, h)``; cleared whenever the files may have changed."""


class MainWindowScanWorkshopMixin:
    """Scan-Werkstatt: edit the student PDFs (order, delete, rotate) before the Zuschnitt.

    Pending edits live in a Tk-free `ScanWorkshopSession`; nothing touches a
    file until "Änderungen übernehmen" (controller transaction over PDFs and
    exam data, undoable with a warning). Leaving the view with pending edits
    asks: übernehmen / verwerfen / abbrechen. Layout contract as everywhere:
    bars packed before the preview, so they never leave the window.
    """

    def _build_scan_workshop_view(self) -> None:
        """Build the view once: header, bars packed at the bottom *before* the preview (never pushed out), page list right, canvas left."""
        root = self._scan_workshop_view
        info_var, pending_var = ui.StringVar(value=""), ui.StringVar(value="")
        header = widgets.Frame(root, style="Surface.TFrame")
        header.pack(side=ui.TOP, fill=ui.X)
        widgets.Label(header, text="Scan-Werkstatt", style="Title.TLabel").pack(side=ui.LEFT)
        widgets.Label(header, textvariable=info_var, style="Muted.TLabel", anchor=ui.W).pack(side=ui.LEFT, fill=ui.X, expand=True, padx=(12, 0))

        actions = widgets.Frame(root, style="Surface.TFrame")
        actions.pack(side=ui.BOTTOM, fill=ui.X, pady=(6, 0))
        widgets.Button(actions, text="Zurück zur Klausur", style="Action.Tinted.TButton", command=self._leave_scan_workshop).pack(side=ui.LEFT)
        auto_button = widgets.Button(actions, text="Auto-Justierung…", style="TButton", command=self._start_scan_auto_adjust)
        auto_button.pack(side=ui.LEFT, padx=(8, 0))
        only_new_var = ui.BooleanVar(value=True)  # shown by `_refresh_only_new_switch` while there are new pages
        only_new_switch = Switch(actions, text="Nur neue Seiten", variable=only_new_var, on_change=self._on_only_new_switched, takefocus=False)
        self._attach_hover_help(only_new_switch, label="Alte Seiten bleiben bei der Auto-Justierung, wie sie sind; die neuen kommen dazwischen")
        widgets.Button(actions, text="Originale wiederherstellen…", style="TButton", command=self._restore_scan_originals).pack(side=ui.LEFT, padx=(8, 0))
        widgets.Button(actions, text="Änderungen übernehmen", style="Action.Primary.TButton", command=self._apply_scan_workshop).pack(side=ui.RIGHT)
        widgets.Button(actions, text="Verwerfen", style="TButton", command=self._discard_scan_workshop).pack(side=ui.RIGHT, padx=(0, 8))
        widgets.Label(actions, textvariable=pending_var, style="Status.TLabel", anchor=ui.W).pack(side=ui.LEFT, fill=ui.X, expand=True, padx=12)

        tools = widgets.Frame(root, style="Surface.TFrame")
        tools.pack(side=ui.BOTTOM, fill=ui.X, pady=(6, 0))
        superpage_button = widgets.Button(tools, text="Superseite", style="TButton", command=self._toggle_scan_superpage, takefocus=False)
        superpage_button.pack(side=ui.LEFT, padx=(0, 12))
        for text, command in (
            ("◄ Person", lambda: self._scan_go_student(-1)), ("Person ►", lambda: self._scan_go_student(1)),
            ("▲ Seite", lambda: self._scan_go_page(-1)), ("Seite ▼", lambda: self._scan_go_page(1)),
            ("Seite nach oben", lambda: self._scan_move_page(-1)), ("Seite nach unten", lambda: self._scan_move_page(1)),
        ):
            widgets.Button(tools, text=text, style="TButton", command=command, takefocus=False).pack(side=ui.LEFT, padx=(0, 6))
        delete_button = widgets.Button(tools, text="Seite löschen", style="TButton", command=self._scan_toggle_delete, takefocus=False)
        delete_button.pack(side=ui.LEFT, padx=(6, 6))
        # Rotate buttons: drawn icons (↺ ↻ are missing from Segoe UI, bw-gui
        # ICON_CONTRACT); the quarter turns keep "90°" next to the icon. The tooltip
        # names the action and reads the key from the shortcut registry.
        for icon, text, label, intent, command in (
            ("rotate_left", "", "Seite nach links drehen", UiIntent.SCAN_ROTATE_CCW, lambda: self._scan_rotate_key(-1)),
            ("rotate_right", "", "Seite nach rechts drehen", UiIntent.SCAN_ROTATE_CW, lambda: self._scan_rotate_key(1)),
            ("rotate_left", "90°", "Seite um 90° nach links drehen", UiIntent.SCAN_ROTATE_90_CCW, lambda: self._scan_rotate_quarter_key(-1)),
            ("rotate_right", "90°", "Seite um 90° nach rechts drehen", UiIntent.SCAN_ROTATE_90_CW, lambda: self._scan_rotate_quarter_key(1)),
        ):
            rotate_button = widgets.Button(tools, text=text, style="TButton", command=command, takefocus=False)
            set_button_icon(rotate_button, icon, text_beside=bool(text))
            rotate_button.pack(side=ui.LEFT, padx=(0, 4))
            self._attach_hover_help(rotate_button, label=label, intent=intent)
        degree_var, degree_hint_var = ui.StringVar(value="0"), ui.StringVar(value="")
        degree_entry = widgets.Entry(tools, textvariable=degree_var, width=7)
        degree_entry.pack(side=ui.LEFT, padx=(8, 2))
        widgets.Label(tools, text="°", style="Muted.TLabel").pack(side=ui.LEFT)
        widgets.Label(tools, textvariable=degree_hint_var, style="Status.TLabel", anchor=ui.W).pack(side=ui.LEFT, fill=ui.X, expand=True, padx=(8, 0))
        on_key(degree_entry, self._on_scan_degree_typed, phase="after")
        bind_widget_keys(degree_entry, ((ENTER, "scan.degree.commit", lambda _event: self._flush_scan_degree()),))
        on_focus_change(degree_entry, on_lost=lambda _change: self._flush_scan_degree())
        shift_row = widgets.Frame(root, style="Surface.TFrame")
        shift_row.pack(side=ui.BOTTOM, fill=ui.X, pady=(6, 0))
        widgets.Label(shift_row, text="Inhalt verschieben:", style="Muted.TLabel").pack(side=ui.LEFT, padx=(0, 6))
        for text, steps in (("←", (-1, 0)), ("→", (1, 0)), ("↑", (0, -1)), ("↓", (0, 1))):
            widgets.Button(shift_row, text=text, style="TButton", width=3, takefocus=False,
                           command=lambda steps=steps: self._scan_shift_key(*steps)).pack(side=ui.LEFT, padx=(0, 4))
        shift_x_var, shift_y_var = ui.StringVar(value="0"), ui.StringVar(value="0")
        shift_entries = []
        for label, variable in (("x", shift_x_var), ("y", shift_y_var)):
            widgets.Label(shift_row, text=label, style="Muted.TLabel").pack(side=ui.LEFT, padx=(8, 2))
            entry = widgets.Entry(shift_row, textvariable=variable, width=6)
            entry.pack(side=ui.LEFT)
            widgets.Label(shift_row, text="cm", style="Muted.TLabel").pack(side=ui.LEFT, padx=(2, 0))
            on_key(entry, self._on_scan_shift_typed, phase="after")
            bind_widget_keys(entry, ((ENTER, f"scan.shift_{label}.commit", lambda _event: self._flush_scan_shift()),))
            on_focus_change(entry, on_lost=lambda _change: self._flush_scan_shift())
            shift_entries.append(entry)
        reset_button = widgets.Button(shift_row, text="Urposition", style="TButton", command=self._scan_reset_position_key, takefocus=False)
        reset_button.pack(side=ui.LEFT, padx=(12, 0))
        self._attach_hover_help(reset_button, label="Drehung und Verschiebung zurücksetzen", intent=UiIntent.SCAN_RESET_POSITION)
        widgets.Label(shift_row, text="Grundseite:", style="Muted.TLabel").pack(side=ui.LEFT, padx=(20, 6))
        slot_dropdown = NavDropdown(shift_row, width=6, on_pick=self._on_scan_slot_picked)
        slot_dropdown.widget.configure(takefocus=False)
        slot_dropdown.widget.pack(side=ui.LEFT)
        missing_button = widgets.Button(shift_row, text="Fehlende Seite", style="TButton", command=self._scan_insert_missing, takefocus=False)
        missing_button.pack(side=ui.LEFT, padx=(20, 0))
        self._attach_hover_help(missing_button, label="Vor dieser Seite fehlt im Scan eine: Lücke einfügen", intent=UiIntent.SCAN_INSERT_MISSING)
        originals_button = widgets.Button(shift_row, text="Originalseiten…", style="TButton", command=self._open_scan_originals, takefocus=False)
        originals_button.pack(side=ui.LEFT, padx=(8, 0))
        hand_over_button = widgets.Button(shift_row, text="Andere Abgabe…", style="TButton", command=self._hand_over_scan_page, takefocus=False)
        hand_over_button.pack(side=ui.LEFT, padx=(8, 0))
        self._attach_hover_help(hand_over_button, label="Diese Seite gehört zu einer anderen Person: dorthin verschieben oder mit ihrer Seite tauschen")
        self._attach_hover_help(originals_button, label="Original dieser Person: einzelne Seiten zurückholen oder die ganze Abgabe zurücksetzen")
        self._attach_hover_help(slot_dropdown.widget, label="Zu welcher Grundseite die Seite gehört; „keine“: Änderungen gelten nur für diese Seite")
        key_help_var = ui.StringVar(value="")  # filled from the bindings on entering (`_start_scan_workshop`)
        widgets.Label(root, textvariable=key_help_var, style="Muted.TLabel", anchor=ui.W).pack(side=ui.BOTTOM, fill=ui.X, pady=(4, 0))

        middle = widgets.Frame(root, style="Surface.TFrame")
        middle.pack(side=ui.TOP, fill=ui.BOTH, expand=True, pady=(8, 0))
        list_panel = widgets.Frame(middle, width=sum(width for _, _, width in PAGE_LIST_COLUMNS) + 24)
        list_panel.pack(side=ui.RIGHT, fill=ui.Y, padx=(8, 0))
        list_panel.pack_propagate(False)
        page_tree = widgets.Treeview(list_panel, columns=[column for column, _, _ in PAGE_LIST_COLUMNS], show="headings", takefocus=False)
        for column, title, width in PAGE_LIST_COLUMNS:
            page_tree.heading(column, text=title)
            page_tree.column(column, width=width, anchor=ui.CENTER, stretch=column == "status")
        page_tree.pack(fill=ui.BOTH, expand=True)
        theme_tree_tags(page_tree, PAGE_LIST_ROW_COLOURS)
        on_treeview_select(page_tree, self._on_scan_page_selected)
        canvas = ui.Canvas(middle, takefocus=0)
        canvas.pack(side=ui.LEFT, fill=ui.BOTH, expand=True)
        theme_canvas(canvas, self._tooltip_theme_key)
        bind_click(canvas, self._on_scan_canvas_click)
        bind_wheel(canvas, self._on_scan_mousewheel)
        on_resize(canvas, lambda _event: self._schedule_scan_render())

        self._scan_view = ScanWorkshopView(
            info_var=info_var, pending_var=pending_var, key_help_var=key_help_var, degree_var=degree_var, degree_hint_var=degree_hint_var,
            degree_entry=degree_entry, shift_x_var=shift_x_var, shift_y_var=shift_y_var, shift_entries=shift_entries, canvas=canvas, page_tree=page_tree, delete_button=delete_button,
            superpage_button=superpage_button, auto_button=auto_button, only_new_var=only_new_var, only_new_switch=only_new_switch, slot_dropdown=slot_dropdown,
        )

    def _start_scan_workshop(self) -> None:
        """Enter the Scan-Werkstatt for the open exam (fresh session, no pending edits); the key line is read from the bindings.

        PDFs that do not fit the exam data are reported at once (`_ask_about_page_counts`).
        If the Werkstatt is open already (menu), it stays as it is, with its pending edits.
        """
        if self._active_view == "scan_workshop" and self._scan_session is not None:
            self._status_var.set("Die Scan-Werkstatt ist schon offen")
            return
        if self._current_exam is None or not self._current_exam.students:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Klausur öffnen.")
            return
        self._stop_correction_mode(silent=True)
        self._scan_view.key_help_var.set(scan_key_help_text(self._runtime_shortcuts.shortcut_for_intent))
        self._scan_session = self._checked_scan_session()
        self._scan_view.super_cache.clear()
        self._scan_view.only_new_var.set(True)
        self._show_view("scan_workshop")
        self._render_scan_workshop()
        self._status_var.set("Scan-Werkstatt aktiv")
        self._ask_about_page_counts()

    def _new_scan_session_keeping_view(self, *, applied: bool = False) -> None:
        """Fresh session after apply/undo/redo, keeping crosshair, person, page position and the Superseiten-Modus.

        The files changed, so the Superseite raster cache is dropped. After
        an apply (``applied``) the recognised Grundseiten stay, renumbered to
        the written pages. GRENZE: after undo/redo they are gone (the old
        page numbers are unknown there) - a new Auto-Justierung finds them again.
        """
        old = self._scan_session
        session = self._checked_scan_session()
        if old is not None:
            if applied:
                session.carry_slots_from(old)
            session.crosshair = old.crosshair
            session.student_index = min(old.student_index, len(session.pdfs) - 1)
            session.position = old.position
            session.set_superpage(old.superpage)
            session.position = max(1, min(old.position, session.page_count_shown()))
        self._scan_view.super_cache.clear()
        self._scan_session = session

    def _refresh_scan_workshop_after_reload(self) -> None:
        """Undo/redo changed files and exam data: drop pending edits (they referred to the old pages)."""
        if self._active_view == "scan_workshop" and self._current_exam is not None:
            self._new_scan_session_keeping_view()
            self._render_scan_workshop()

    def _leave_scan_workshop(self) -> None:
        """Esc and "Zurück zur Klausur": back to the exam (`_confirm_leave_scan_workshop`); a running Auto-Justierung is only cancelled, the view stays."""
        if self._cancel_scan_auto_adjust() or not self._confirm_leave_scan_workshop():
            return
        self._show_detail_mode()
        self._status_var.set("Scan-Werkstatt verlassen")

    def _confirm_closing_exam(self) -> bool:
        """Before the exam or the program closes: ask once about everything unsaved (Werkstatt edits, Zuschnitt drafts); ``True`` = go on.

        Tasks typed in the Zuschnitt are saved first; if they are rejected,
        that message is the only one and the Zuschnitt stays open.
        """
        if self._zuschnitt_step() is not None and not self._commit_reading_fields_if_possible():
            return False
        if self._scan_session is not None and self._scan_session.changed_pdfs():
            return self._confirm_leave_scan_workshop(lost_drafts=self._open_drafts_listing())
        return self._confirm_discard_drafts()

    def _confirm_leave_scan_workshop(self, *, lost_drafts: str | None = None) -> bool:
        """The one way out of the Werkstatt: with pending edits ask once (übernehmen / verwerfen / abbrechen), then end the session.

        Every way that shows another view calls this first and stops on
        ``False``, so pending edits are never lost without a question.
        Without a session it is simply ``True``.

        Args:
            lost_drafts: Listing of open Zuschnitt drafts that get lost too
                (closing the exam); named in the same question, so there is
                never a second one.

        The question already lists what "übernehmen" changes (same text as the
        button's confirmation), so choosing it applies directly - never a
        second question after the first (user rule). If planning fails, the
        error is shown and only "Verwerfen" stays available.
        """
        self._cancel_scan_auto_adjust()
        session = self._scan_session
        if session is not None and session.changed_pdfs():
            planned = self._plan_scan_workshop_apply()
            details = planned[2] if planned is not None else "Übernehmen ist nicht möglich (Planung fehlgeschlagen)."
            if lost_drafts:
                details += f"\n\n{LOST_DRAFTS_TEXT}\n{lost_drafts}"
            choice = choicedialog.askchoice(
                "Scan-Werkstatt verlassen",
                f"Es gibt ungespeicherte Änderungen bei {len(session.changed_pdfs())} Person(en).\n\n{details}",
                (
                    ChoiceOption("apply", "Änderungen übernehmen", "PDFs werden geändert, Originale gesichert.", enabled=planned is not None),
                    ChoiceOption("discard", "Verwerfen", "Alle offenen Änderungen gehen verloren."),
                ),
            )
            if choice is None or (choice == "apply" and not self._run_scan_workshop_apply(planned[0], planned[1])):
                return False
        self._end_scan_session()
        return True

    def _end_scan_session(self) -> None:
        """The one way to drop the Werkstatt session (leave, close exam, release files): a running Auto-Justierung stops first."""
        self._cancel_scan_auto_adjust()
        self._scan_session = None
        if self._scan_view is not None:
            self._scan_view.super_cache.clear()

    def _discard_scan_workshop(self) -> None:
        """"Verwerfen": drop all pending edits after a confirmation; files are never touched."""
        session = self._scan_session
        if session is None or self._scan_auto_running() or not session.changed_pdfs():
            return
        if messagebox.askyesno("Verwerfen", f"Alle offenen Änderungen ({len(session.changed_pdfs())} Person(en)) verwerfen?"):
            session.discard()
            self._render_scan_workshop()

    def _plan_scan_workshop_apply(self) -> tuple[dict, Any, str] | None:
        """``(states, remap, details text)`` of the pending edits; ``None`` if planning failed (reported).

        The details text says whose PDFs change and what gets dropped; it is
        the one wording for the button's confirmation and the leave question.
        """
        session = self._scan_session
        changed = session.changed_pdfs()
        states = {pdf: session.states[pdf] for pdf in changed}
        try:
            remap = self._controller.plan_scan_workshop_apply(exam=self._current_exam, states=states)
        except Exception as exc:
            messagebox.showerror("Scan-Werkstatt", f"Planung fehlgeschlagen:\n{exc}")
            return None
        names = ", ".join(session.display_names[pdf] for pdf in changed)
        text = f"Geändert werden die PDFs von: {names}.\n\nDie Originale werden im Klausurordner unter .korrektor_originale gesichert."
        if remap.dropped:
            text += "\n\nDabei entfällt:\n" + bullet_listing(remap.dropped, _MAX_LISTED)
        if remap.handed_over:
            text += "\n\nZu einer anderen Abgabe gehen, mit Zeichen und eigenen Bereichen:\n" + bullet_listing(remap.handed_over, _MAX_LISTED)
        if remap.followed:
            text += "\n\nMit ihrer Seite wandern:\n" + bullet_listing(remap.followed, _MAX_LISTED)
        scores = self._controller.load_scores_for_exam(exam=self._current_exam) if remap.moved_pages else {}
        if to_check := moved_score_lines(self._current_exam.students, remap.moved_pages, scores):
            text += (
                "\n\nHier liegt danach eine andere Seite unter einem Bereich, für den schon Punkte eingetragen sind. "
                "Die Punkte bleiben bei ihrer Person und Aufgabe, bitte prüfen:\n" + bullet_listing(to_check, _MAX_LISTED)
            )
        text += (
            "\n\nSymbole wandern mit ihrer Seite (auch beim Drehen). Markierungen, die schon in den PDFs stehen, "
            "kommen danach von selbst neu hinein (spätestens vor dem Sammelexport).\n\n"
            "Rückgängig ist mit Strg+Z möglich, später mit „Originale wiederherstellen…“, solange danach nichts korrigiert wurde."
        )
        return states, remap, text

    def _apply_scan_workshop(self) -> bool:
        """"Änderungen übernehmen": confirm (with what gets dropped), then run the controller transaction."""
        session = self._scan_session
        if self._scan_auto_running():
            return False
        if session is None or self._controller is None or not session.changed_pdfs():
            return True
        planned = self._plan_scan_workshop_apply()
        if planned is None or not messagebox.askyesno("Änderungen übernehmen", planned[2] + " Übernehmen?"):
            return False
        return self._run_scan_workshop_apply(planned[0], planned[1])

    def _run_scan_workshop_apply(self, states: dict, remap: Any) -> bool:
        """Run the controller transaction for already confirmed edits; refresh the view on success."""
        updated = self._controller.apply_scan_workshop_immediate(exam=self._current_exam, states=states, remap=remap)
        if updated is None:
            return False
        self._current_exam = updated
        self._apply_detail_labels(updated)
        self._new_scan_session_keeping_view(applied=True)
        self._render_scan_workshop()
        return True
