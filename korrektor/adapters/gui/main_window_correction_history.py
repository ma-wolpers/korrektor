"""Undo and redo on the tool bar, and the drawer of "Rückgängig" with the last steps.

The bar's two commands are the ones of the menu "Bearbeiten". The drawer names the steps undo
would take back one after another, each with its place; a click takes back everything up to and
including that step. What counts as a step decides the controller (`undoable_steps`).
"""

from __future__ import annotations

from korrektor.adapters.gui.main_window_correction_text_edit import one_line
from korrektor.adapters.gui.tool_bar_command import ToolBarCommand
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.adapters.undo import HistoryAction

from bw_gui.contracts.tool_bar import ToolItem, ToolKind, ToolSlot
from bw_gui.runtime import ui, widgets
from bw_gui.runtime.idle_render import IdleRenderScheduler
from bw_gui.widgets import ButtonRow, ButtonRows, TileFace

UNDO_SLOT = "undo"
_STEPS = 8
PINNED_ROWS = 3
"""So many lines a pinned drawer lists: it takes its height from the page."""
_ROW_CHARS = 54


class MainWindowCorrectionHistoryMixin:
    """The commands and the list of steps."""

    def _build_correction_history(self) -> None:
        """Follow the history from now on; needs the canvas, comes before the tool bar."""
        self._history_rows: ButtonRows | None = None
        self._history_renders = IdleRenderScheduler(self._correction_canvas)
        self.deps.undo_history.on_change = lambda: self._history_renders.mark("rows", self._refresh_history_rows)

    def _history_commands(self) -> tuple[ToolBarCommand, ...]:
        """Undo and redo, as in the menu "Bearbeiten"; the keys in their names are known once the program's shortcuts are."""
        return tuple(
            ToolBarCommand(ToolItem(key, self._menu_label(name, intent), ToolKind.COMMAND), TileFace(icon=key), run)
            for key, name, intent, run in (
                (UNDO_SLOT, "Rückgängig", UiIntent.GLOBAL_UNDO, self._menu_undo),
                ("redo", "Wiederholen", UiIntent.GLOBAL_REDO, self._menu_redo),
            )
        )

    def _history_slots(self) -> tuple[ToolSlot, ...]:
        """The places of both; a click on the first only takes back one step, its drawer has the others."""
        undo, redo = self._history_commands()
        return ToolSlot(UNDO_SLOT, "Rückgängig", (undo.item,), own_content=True, starts_group=True), ToolSlot.single(redo.item)

    def _fill_history_drawer(self, area: widgets.Frame) -> None:
        """The list of steps in the drawer."""
        widgets.Label(area, text="Zurück bis einschließlich:", style="Muted.TLabel").pack(anchor=ui.W, padx=4, pady=(2, 0))
        self._history_rows = ButtonRows(area, empty="Noch nichts zu tun")
        self._history_rows.pack(fill=ui.X, padx=4, pady=2)
        self._refresh_history_rows()

    def _refresh_history_rows(self) -> None:
        """Show the steps as they are now, if the drawer is open."""
        rows = self._history_rows
        if rows is None or not rows.winfo_exists() or self._controller is None:
            return
        limit = PINNED_ROWS if self._tool_bar_model.pinned == UNDO_SLOT else _STEPS
        shown = []
        for step, text in self._controller.undoable_steps(limit):
            label = one_line(text, _ROW_CHARS)
            shown.append(ButtonRow(label, lambda step=step: self._undo_through(step), tooltip=text if label != text else ""))
        rows.show(shown)

    def _undo_through(self, step: HistoryAction) -> None:
        """Take back everything up to and including this step; typed points count first (`_menu_undo`)."""
        self._tool_bar.close_drawer()
        if self._controller is not None and self._commit_points_if_possible():
            self._run_history_step(lambda: self._controller.undo_through(step))
