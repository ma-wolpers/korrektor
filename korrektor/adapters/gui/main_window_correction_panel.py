"""Korrektur: the right column as a bw-gui ``ModulePanel`` (modules below each other, remembered which are collapsed).

Modules (display order) and what has to be visible together:

* ``grade`` "Bewerten" (primary, Schritt 1): points, expectation horizon,
  "Fertig", note on the task - the core of grading, always together.
* ``results`` "Ergebnisse eintragen" (primary, Schritt 2 only).
* ``solution`` "Lösung" (Schritt 1 only, and only with a printed solution:
  `main_window_correction_solution.py` decides when it is shown).
* ``supersymbol`` "Supersymbol (Filter)" (Schritt 1 only, collapsed by default).

They stand below each other, without a choice of layout: Schritt 1 has two or
three, Schritt 2 one (bw-gui ``MODULE_PANEL_CONTRACT.md``). What the user collapsed is stored in
``AppRuntimeSettings.correction_panel_collapsed``. The tools are not here but on the bar beside the page
(`main_window_correction_tool_bar.py`). The steps hide what they do not use (`set_module_hidden`).
"""

from __future__ import annotations

from korrektor.infrastructure.repositories.json_app_settings_repository import AppRuntimeSettings

from bw_gui.runtime import widgets
from bw_gui.widgets import ModulePanel, ModulePanelState

MODULE_GRADE = "grade"
MODULE_RESULTS = "results"
MODULE_SOLUTION = "solution"
MODULE_SUPERSYMBOL = "supersymbol"

_MODULES = (
    (MODULE_GRADE, "Bewerten", True),
    (MODULE_RESULTS, "Ergebnisse eintragen", True),
    (MODULE_SOLUTION, "Lösung", False),
    (MODULE_SUPERSYMBOL, "Supersymbol (Filter)", False),
)
DEFAULT_COLLAPSED = frozenset({MODULE_SUPERSYMBOL})


def panel_state_from_settings(settings: AppRuntimeSettings) -> ModulePanelState:
    """The stored collapsed modules, or the default (only Supersymbol collapsed) if nothing is stored."""
    collapsed = DEFAULT_COLLAPSED if settings.correction_panel_collapsed is None else frozenset(settings.correction_panel_collapsed)
    return ModulePanelState(collapsed=collapsed)


class MainWindowCorrectionPanelMixin:
    """Builds the module panel of the correction view and stores what is collapsed."""

    def _build_correction_panel(self, parent) -> ModulePanel:
        """Create the panel with every module (``results`` hidden: Schritt 1 is the start step; ``solution`` until it has one)."""
        panel = ModulePanel(
            parent,
            state=panel_state_from_settings(self.deps.runtime_settings),
            on_change=self._on_correction_panel_changed,
            layout_options=(),
            style="Surface.TFrame",
            padding=(8, 0, 0, 0),
        )
        for key, title, primary in _MODULES:
            panel.add_module(key, title, primary=primary)
        panel.set_module_hidden(MODULE_RESULTS, True)
        panel.set_module_hidden(MODULE_SOLUTION, True)
        self._correction_panel = panel
        return panel

    def _correction_module(self, key: str) -> widgets.Frame:
        """Content frame of module ``key`` - the parent for that module's widgets."""
        return self._correction_panel.module(key).content

    def _on_correction_panel_changed(self, state: ModulePanelState) -> None:
        """Store what the user collapsed or opened."""
        self._change_settings(correction_panel_collapsed=tuple(sorted(state.collapsed)))
