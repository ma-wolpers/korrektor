"""Korrektur in two steps, like the Zuschnitt: Schritt 1 "Aufgaben bewerten", Schritt 2 "Ergebnisse eintragen".

Schritt 1 is the task-centric correction (one (sub)task at a time, its regions
stacked). Schritt 2 shows whole pages - the Superseite of all persons or one
person's page - and inserts Note, Prozent or Punkte of any task as
Seitenmarken, independent of the regions (`main_window_correction_results*.py`).

``self._correction_step`` (`CORRECTION_STEP_TASKS` / `CORRECTION_STEP_RESULTS`)
is the one state; `_show_correction_step` only arranges the widgets for it
(title, header dropdowns, form blocks) and never renders, so start/stop of the
correction can reset it without side effects. `_switch_correction_step` is the
user's move: save the entries of Schritt 1, switch, render.
"""

from __future__ import annotations

from app.adapters.gui.main_window_constants import CORRECTION_STEP_RESULTS, CORRECTION_STEP_TASKS

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.runtime import ui, widgets

_TITLES = {
    CORRECTION_STEP_TASKS: "Korrektur · Schritt 1: Aufgaben bewerten",
    CORRECTION_STEP_RESULTS: "Korrektur · Schritt 2: Ergebnisse eintragen",
}
_BUTTON_TEXTS = {CORRECTION_STEP_TASKS: "Schritt 2: Ergebnisse ▶", CORRECTION_STEP_RESULTS: "◀ Schritt 1: Aufgaben"}


class MainWindowCorrectionStepsMixin:
    """State and widget arrangement of the two correction steps."""

    def _build_correction_step_button(self, parent: widgets.Frame) -> None:
        """The step switch in the correction action row (right side, left of the zoom buttons)."""
        self._correction_step_button = widgets.Button(
            parent, text=_BUTTON_TEXTS[CORRECTION_STEP_TASKS], style="SecondaryAction.TButton", command=self._toggle_correction_step
        )
        self._correction_step_button.pack(side=ui.RIGHT, padx=(0, 12))
        self._attach_hover_help(
            self._correction_step_button,
            label="Zwischen Schritt 1 (Aufgaben bewerten) und Schritt 2 (Note, Prozent und Punkte frei auf den Seiten eintragen) wechseln",
        )

    def _correction_in_results_step(self) -> bool:
        """True while the correction shows Schritt 2 ("Ergebnisse eintragen")."""
        return self._correction_mode_active and self._correction_step == CORRECTION_STEP_RESULTS

    def _toggle_correction_step(self) -> None:
        """Step button: Schritt 1 ↔ Schritt 2."""
        target = CORRECTION_STEP_TASKS if self._correction_step == CORRECTION_STEP_RESULTS else CORRECTION_STEP_RESULTS
        self._switch_correction_step(target)

    def _switch_correction_step(self, step: str) -> None:
        """Change to ``step``: save points/comment of Schritt 1 first, then arrange and render the new step."""
        if not self._correction_mode_active or step == self._correction_step:
            return
        self._cancel_supersymbol_filter()
        self._save_current_correction_score()
        self._save_current_correction_comment()
        self._correction_selected_annotation_id = None
        self._show_correction_step(step)
        if step == CORRECTION_STEP_TASKS:
            self._on_correction_task_switched()
        else:
            self._refresh_results_scope_choices()
            self._render_correction_preview()
        self._refresh_correction_nav_dropdowns()
        self._focus_first_input_field()
        self._status_var.set(_TITLES[step])

    def _show_correction_step(self, step: str) -> None:
        """Arrange title, header dropdowns and form blocks for ``step`` (no rendering, no saving).

        Schritt 1 shows "Aufgabe", the points/comment form, the symbol grid
        and the Supersymbol; Schritt 2 shows "Seite" and the Ergebnisse block
        instead. Colour, size/rotation and "Durchdrücken" stay in both steps.
        """
        self._correction_step = step
        self._correction_title_var.set(_TITLES[step])
        self._correction_step_button.configure(text=_BUTTON_TEXTS[step])
        results = step == CORRECTION_STEP_RESULTS
        markers = self._correction_marker_controls_frame
        if results:
            self._correction_task_nav_frame.pack_forget()
            self._results_page_nav_frame.pack(side=ui.LEFT, before=self._correction_student_nav_frame)
            self._correction_max_points_var.set("")
            self._correction_form_frame.pack_forget()
            self._supersymbol_controls_frame.pack_forget()
            self._marker_palette_grid.pack_forget()
            self._results_controls_frame.pack(fill=ui.X, pady=(8, 0), before=markers)
            return
        self._results_page_nav_frame.pack_forget()
        self._correction_task_nav_frame.pack(side=ui.LEFT, before=self._correction_student_nav_frame)
        self._results_controls_frame.pack_forget()
        self._correction_form_frame.pack(fill=ui.X, pady=(8, 0), before=markers)
        self._marker_palette_grid.pack(anchor=ui.W, pady=(6, 0), before=self._marker_transform_row)
        self._supersymbol_controls_frame.pack(fill=ui.X, pady=(10, 0), after=markers)
