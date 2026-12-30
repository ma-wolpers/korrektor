"""Korrektur in two steps, like the Zuschnitt: Schritt 1 "Aufgaben bewerten", Schritt 2 "Ergebnisse eintragen".

Schritt 1 is the task-centric correction (one (sub)task at a time, its regions
stacked). Schritt 2 shows whole pages - the Superseite of all persons or one
person's page - and inserts Note, Prozent or Punkte of any task as
Seitenmarken, independent of the regions (`main_window_correction_results*.py`).

``self._correction_step`` (`CORRECTION_STEP_TASKS` / `CORRECTION_STEP_RESULTS`)
is the one state; `_show_correction_step` only arranges the widgets for it
(header dropdowns, form blocks, tools) and never renders, so start/stop of the
correction can reset it without side effects. `_switch_correction_step` is the
user's move: save the entries of Schritt 1, switch, render.
"""

from __future__ import annotations

from korrektor.adapters.gui.main_window_constants import CORRECTION_STEP_RESULTS, CORRECTION_STEP_TASKS
from korrektor.adapters.gui.main_window_correction_panel import MODULE_GRADE, MODULE_RESULTS, MODULE_SUPERSYMBOL

from bw_gui.runtime import ui, widgets
from bw_gui.widgets import FlowFrame

_TITLES = {
    CORRECTION_STEP_TASKS: "Korrektur · Schritt 1: Aufgaben bewerten",
    CORRECTION_STEP_RESULTS: "Korrektur · Schritt 2: Ergebnisse eintragen",
}
_BUTTON_TEXTS = {CORRECTION_STEP_TASKS: "Schritt 2: Ergebnisse ►", CORRECTION_STEP_RESULTS: "◄ Schritt 1: Aufgaben"}


class MainWindowCorrectionStepsMixin:
    """State and widget arrangement of the two correction steps."""

    def _build_correction_step_button(self, parent: FlowFrame) -> None:
        """The step switch in the header; it names the other step, so it also says which one is shown.

        It sits in a frame of its own (`_correction_step_frame`), which also holds
        "Kreuze lesen" while that applies (`main_window_checkbox_reading.py`): a
        `FlowFrame` places every child it has, so a button that comes and goes
        lives inside one that stays.
        """
        self._correction_step_frame = parent.add(widgets.Frame(parent, style="Surface.TFrame"))
        self._correction_step_button = widgets.Button(
            self._correction_step_frame, text=_BUTTON_TEXTS[CORRECTION_STEP_TASKS], style="TButton", command=self._toggle_correction_step
        )
        self._correction_step_button.pack(side=ui.LEFT)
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
        """Change to ``step``: save points and note of Schritt 1 first, then arrange and render the new step."""
        if not self._correction_mode_active or step == self._correction_step:
            return
        self._cancel_supersymbol_filter()
        self._commit_points_if_possible()
        self._mark_selection.clear()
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
        """Arrange header dropdowns, form blocks and tools for ``step`` (no rendering, no saving).

        Schritt 1 shows "Aufgabe", the modules "Bewerten" (points, note) and
        "Supersymbol" and the tools on the bar; Schritt 2 shows "Seite" and the
        module "Ergebnisse eintragen" instead. Colours, undo and the commands
        for selected marks stay on the bar in both steps. Only module visibility changes
        (`set_module_hidden`), never the user's arrangement.
        """
        self._correction_step = step
        self._correction_step_button.configure(text=_BUTTON_TEXTS[step])
        results = step == CORRECTION_STEP_RESULTS
        if results:
            self._correction_task_nav_frame.pack_forget()
            self._results_page_nav_frame.pack(side=ui.LEFT, before=self._correction_student_nav_frame)
            self._correction_max_points_var.set("")
        else:
            self._results_page_nav_frame.pack_forget()
            self._correction_task_nav_frame.pack(side=ui.LEFT, before=self._correction_student_nav_frame)
        panel = self._correction_panel
        panel.set_module_hidden(MODULE_GRADE, results)
        panel.set_module_hidden(MODULE_SUPERSYMBOL, results)
        panel.set_module_hidden(MODULE_RESULTS, not results)
        self._show_tools_on_bar(not results)
        self._refresh_correction_cursor()
