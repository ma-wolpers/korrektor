"""Korrektur-Schritt 2 "Ergebnisse eintragen": the controls and inserting a value with a click (Mixin).

The form block offers what to insert: "Wert" (Note / Prozent / Punkte), "Wert
von" (gesamte Klausur, every whole task, every subtask - independent of the
current task of Schritt 1) and "Gesamtpunktzahl anzeigen". A click on a free
spot of the shown page inserts it as a Seitenmarke via
`UiIntentController.apply_live_value_immediate`: on the Superseite for every
person who has this page, otherwise only for the person shown. The page view
itself lives in `main_window_correction_results_view.py`; the step switch in
`main_window_correction_steps.py`.
"""

from __future__ import annotations

from app.adapters.gui.dialog_services import messagebox
from app.adapters.gui.main_window_constants import RESULTS_KIND_BY_LABEL, SUPERPOSITION_WHOLE_EXAM_LABEL
from app.core.domain.annotation_move import clamp_into_box
from app.core.domain.model_students import LIVE_GRADE, LIVE_POINTS, LiveValue

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.runtime import on_combobox_select, ui, widgets
from bw_gui.widgets import Checkbox, Switch

# Reason shown for the chosen "Wert" only (compact UI: one line, full width).
_KIND_HINTS = {
    "Note": "Note der ganzen Klausur nach dem Notenschlüssel – wie in der Auswertung.",
    "Prozent": "Anteil der erreichten Punkte an den Punkten von „Wert von“.",
    "Punkte": "Erreichte Punkte von „Wert von“; Bonusaufgaben zählen nicht zum Maximum.",
}


class MainWindowCorrectionResultsMixin:
    """Controls of Korrektur-Schritt 2 and the click that inserts a value."""

    def _build_correction_view_form_results(self) -> None:
        """Build the "Ergebnisse" block (not packed: `_show_correction_step` shows it in Schritt 2 only)."""
        frame = widgets.Frame(self._correction_form_panel.content, style="Surface.TFrame")
        self._results_controls_frame = frame
        widgets.Label(frame, text="Ergebnisse eintragen", style="Muted.TLabel").pack(anchor=ui.W)

        kind_row = widgets.Frame(frame, style="Surface.TFrame")
        kind_row.pack(fill=ui.X, pady=(4, 0))
        widgets.Label(kind_row, text="Wert", style="Muted.TLabel").pack(side=ui.LEFT)
        kind_combo = widgets.Combobox(
            kind_row, textvariable=self._results_kind_var, state="readonly", width=10, values=tuple(RESULTS_KIND_BY_LABEL)
        )
        kind_combo.pack(side=ui.LEFT, padx=(8, 0))
        on_combobox_select(kind_combo, lambda _event: self._refresh_results_kind_state())
        widgets.Label(kind_row, text="Wert von", style="Muted.TLabel").pack(side=ui.LEFT, padx=(14, 0))
        self._results_scope_combo = widgets.Combobox(kind_row, textvariable=self._results_scope_var, state="readonly", width=26, values=())
        self._results_scope_combo.pack(side=ui.LEFT, padx=(8, 0))
        self._attach_hover_help(self._results_scope_combo, label="Wofür Punkte bzw. Prozent eingefügt werden: gesamte Klausur, ganze Aufgabe oder eine Teilaufgabe")

        self._results_kind_hint_var = ui.StringVar(value="")
        widgets.Label(frame, textvariable=self._results_kind_hint_var, style="Muted.TLabel", wraplength=420).pack(anchor=ui.W, fill=ui.X, pady=(4, 0))

        self._results_show_max_check = Checkbox(frame, text="Gesamtpunktzahl anzeigen", variable=self._results_show_max_var)
        self._results_show_max_check.pack(anchor=ui.W, pady=(4, 0))
        self._attach_hover_help(self._results_show_max_check, label="Punkte als z. B. „7/10“ statt nur „7“")

        superpage = Switch(frame, text="Superseite (alle Personen überlagert)", variable=self._results_superpage_var, on_change=lambda _on: self._on_results_superpage_toggled())
        superpage.pack(anchor=ui.W, pady=(6, 0))
        self._attach_hover_help(superpage, label="An: Klick fügt bei allen Personen mit dieser Seite ein. Aus: nur bei der gezeigten Person (z. B. auf einer Seite, die nur sie hat)")
        self._refresh_results_kind_state()

    def _results_scope_options(self) -> dict[str, list[str]]:
        """``{Anzeigetext: task_codes}`` for "Wert von": gesamte Klausur (``[]``), every subtask, every whole task."""
        codes = [task.code for task in self._current_exam.tasks] if self._current_exam is not None else []
        return {SUPERPOSITION_WHOLE_EXAM_LABEL: [], **self._task_scope_options(codes)}

    def _refresh_results_scope_choices(self) -> None:
        """Offer the "Wert von" choices of the open exam; keep a still offered selection, else "Gesamte Klausur"."""
        values = tuple(self._results_scope_options())
        self._results_scope_combo["values"] = values
        if self._results_scope_var.get() not in values:
            self._results_scope_var.set(values[0])
        self._refresh_results_kind_state()

    def _refresh_results_kind_state(self) -> None:
        """Show the reason of the chosen "Wert"; "Wert von" only matters for Punkte/Prozent, "Gesamtpunktzahl" only for Punkte."""
        label = self._results_kind_var.get()
        kind = RESULTS_KIND_BY_LABEL.get(label, LIVE_GRADE)
        self._results_kind_hint_var.set(_KIND_HINTS.get(label, ""))
        self._results_scope_combo.configure(state="disabled" if kind == LIVE_GRADE else "readonly")
        self._results_show_max_check.configure(state="normal" if kind == LIVE_POINTS else "disabled")

    def _results_value(self) -> LiveValue | None:
        """The value the controls describe, or ``None`` (with a hint) if "Wert von" names nothing offered."""
        kind = RESULTS_KIND_BY_LABEL.get(self._results_kind_var.get(), LIVE_GRADE)
        if kind == LIVE_GRADE:
            return LiveValue(LIVE_GRADE)
        options = self._results_scope_options()
        if self._results_scope_var.get() not in options:
            messagebox.showinfo("Hinweis", "Bitte unter „Wert von“ wählen, wofür eingefügt wird.")
            return None
        codes = tuple(options[self._results_scope_var.get()])
        return LiveValue(kind, codes, kind == LIVE_POINTS and self._results_show_max_var.get())

    def _apply_results_value_at(self, canvas_x: float, canvas_y: float) -> bool:
        """Insert the chosen value at the clicked spot of the shown page, for every target person, as one undo step."""
        if self._current_exam is None or self._controller is None:
            return False
        segment = self._segment_at(canvas_y)
        if segment is None or not segment.holds_page_marks:
            return False
        pdf_pos = self._canvas_to_pdf_coords(canvas_x, canvas_y, segment)
        value = self._results_value()
        targets = self._results_target_students()
        if pdf_pos is None or value is None or not targets:
            return False
        x, y = clamp_into_box(pdf_pos[0], pdf_pos[1], segment.clip_box)
        updated = self._controller.apply_live_value_immediate(
            exam=self._current_exam,
            value=value,
            page_number=segment.page_number,
            student_ids=[student.student_id for student in targets],
            color_hex=self._current_marker_color_hex(),
            font_size=self._default_annotation_font_size,
            x=x,
            y=y,
        )
        if updated is None:
            return False
        self._current_exam = updated
        self._render_correction_preview()
        self._status_var.set(f"{self._results_kind_var.get()} eingefügt ({len(targets)} {'Person' if len(targets) == 1 else 'Personen'})")
        return True
