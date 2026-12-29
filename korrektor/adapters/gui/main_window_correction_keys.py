"""Correction keyboard: symbol shortcuts, digits into the points field, Space/Ctrl+Space, arrows in fields.

Where each key works (the bindings themselves are declared centrally in
``main_window_shortcut_table.py``; this mixin holds the handlers and the gating):

* **Tool letters** (``shortcut`` of each of the `TOOLS`; ``t`` vs. Shift+``T`` are
  different keys), **digits**, **Space** ("Fertig korrigiert") and **Ctrl+Space**
  ("Aufgabe: alle als fertig markieren") fire on the canvas, the window and in the
  points field - never in the comment field or any other text field (the app-level
  bindings use ``allow_when_text_input=False``), and never while a native control
  whose own Tk binding uses that key has the focus (``applies_when``): plain Space
  stays with a focused button, switch or combobox; Ctrl+Space only with a focused
  ordinary button or radiobutton - bw-gui's ``Switch``/``Checkbox`` react to plain
  Space only (exact modifiers), so Ctrl+Space on them is the "alle" shortcut.
* In the **points field** the same letters and Space/Ctrl+Space are bound on the
  field itself (widget binder, runs before the Entry's class bindings), so they act
  as shortcuts instead of being typed; digits are typed there as usual.
* A **digit** typed elsewhere jumps into the points field and starts a new value
  with that digit (the field's old content is replaced, like typing into the
  pre-selected field after navigation). While the Abhakeliste scores the task
  (Blattwerk addon, `_checklist_active`) the same keys toggle expectation 1-9,
  ``0`` = 10 instead (`_on_checklist_digit`) - no binding of its own. **Ctrl+1-9**
  apply that expectation to every person who is not finished (`_on_checklist_ctrl_digit`,
  same as Ctrl+click on the box); Ctrl+0 stays "Zoom zurücksetzen".
* **Enter** saves, marks as finished and goes on (`main_window_correction_go_on.py`), in the points
  field and outside of text fields.
* **Arrow keys and Entf** belong to the text cursor in the comment field and in a text on the
  page (``_types_free_text``); in every other field of the correction the arrows keep
  navigating (``_arrow_keys_stay_in_field``) and Entf deletes the selected mark.
"""

from __future__ import annotations

from korrektor.adapters.gui.key_help import CORRECTION, CORRECTION_TOOLS, KeyHelp
from korrektor.adapters.gui.local_keys import ENTER
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.mark_tools import TOOL_BY_KEY, TOOL_GROUPS, TOOLS

from bw_gui.contracts.events import EventResult
from bw_gui.contracts.key_spec import KeySpec
from bw_gui.contracts.keybinding import UI_MODE_PREVIEW
from bw_gui.runtime import ui, widgets

SPACE = KeySpec.parse("Space")
CTRL_SPACE = KeySpec.parse("Ctrl+Space (tolerate: Shift)")
DIGITS = "0123456789"
# Ctrl+0 stays "Zoom zurücksetzen" (main_window_shortcut_table.py) - GRENZE: expectation 10
# for everybody only by Ctrl+click.
CTRL_DIGITS = "123456789"
_OWNS_SPACE = (widgets.Button, widgets.Checkbutton, widgets.Radiobutton, widgets.Combobox, ui.Button, ui.Checkbutton, ui.Radiobutton)
# Tk's own Space binding of these classes also fires with Ctrl held; bw-gui toggles
# (ttk.Checkbutton) do not (bw-gui TOGGLE_CONTRACT, "Space is exact").
_OWNS_CTRL_SPACE = (widgets.Button, widgets.Radiobutton, ui.Button, ui.Radiobutton)


class MainWindowCorrectionKeysMixin:
    """Handlers and gating of the correction view's single-key shortcuts."""

    def _correction_keys_active(self) -> bool:
        """True while the correction view shows Schritt 1 (symbols, digits, "Fertig" belong to bewerten, not to Schritt 2)."""
        return self._active_view == "correction" and self._correction_mode_active and not self._correction_in_results_step()

    def _event_widget(self, event):
        """The widget a key event went to (falls back to the focus widget)."""
        widget = getattr(event, "widget", None)
        return widget if widget is not None else self.root.focus_get()

    def _correction_hotkey_applies(self, event) -> bool:
        """``applies_when`` of letters, digits and Space: not while a native control owning Space has the focus."""
        return not isinstance(self._event_widget(event), _OWNS_SPACE)

    def _correction_ctrl_space_applies(self, event) -> bool:
        """``applies_when`` of Ctrl+Space: only a focused button/radiobutton keeps it (Tk activates them)."""
        return not isinstance(self._event_widget(event), _OWNS_CTRL_SPACE)

    def _arrow_keys_stay_in_field(self) -> bool:
        """True if an arrow key must stay in the focused field instead of navigating.

        Outside the correction every text field keeps its arrows (as before); in the
        correction only free text does - the points field keeps navigating.
        Single place for the guard all arrow handlers share (`main_window_dispatch.py`).
        """
        widget = self.root.focus_get()
        if not self._is_editable_widget(widget):
            return False
        return not self._correction_keys_active() or self._types_free_text()

    def _types_free_text(self) -> bool:
        """True while the focus is in the comment field or in a text on the page."""
        focus, field = self.root.focus_get(), self._mark_text_editor.field
        return focus is self._correction_comment_entry or (field is not None and focus is field.text)

    def _on_marker_tool_key(self, tool_key: str):
        """Tool letter: make this the current tool (status line names it)."""
        if not self._correction_keys_active():
            return None
        self._set_correction_marker_tool(tool_key)
        self._status_var.set(f"Werkzeug: {TOOL_BY_KEY[tool_key].label}")
        return EventResult.HANDLED

    def _on_digit_key(self, digit: str):
        """Digit outside a text field: jump into the points field and start the value with ``digit``."""
        if not self._correction_keys_active():
            return None
        if self._checklist_active():
            return self._on_checklist_digit(digit)
        entry = self._correction_points_entry
        if str(entry.cget("state")) == "disabled":
            self._status_var.set("Fertig korrigiert – Punkte sind gesperrt (Leertaste hebt das auf).")
            return EventResult.HANDLED
        entry.focus_set()
        self._correction_points_var.set(digit)
        entry.selection_clear()
        entry.icursor(ui.END)
        return EventResult.HANDLED

    def _on_ctrl_digit_key(self, digit: str):
        """Ctrl+1-9: in the Abhakeliste the expectation for every person who is not finished; otherwise not ours."""
        if not self._correction_keys_active() or not self._checklist_active():
            return None
        return self._on_checklist_ctrl_digit(digit)

    def _on_space_key(self, _event=None):
        """Space: toggle "Fertig korrigiert" of the current person (same as a click on the switch)."""
        return self._invoke_correction_switch(self._correction_finished_check)

    def _on_ctrl_space_key(self, _event=None):
        """Ctrl+Space: toggle "Aufgabe: alle als fertig markieren" (same as a click on that switch)."""
        return self._invoke_correction_switch(self._correction_finished_all_check)

    def _invoke_correction_switch(self, switch):
        """Click ``switch`` if it exists and is enabled; the key is consumed in the correction either way."""
        if not self._correction_keys_active():
            return None
        if switch is not None and str(switch.cget("state")) != "disabled":
            switch.invoke()
        return EventResult.HANDLED

    def _points_entry_hotkey_rows(self) -> list[tuple[KeySpec, str, object]]:
        """Widget-binder rows for the points field: symbol letters, Space and Ctrl+Space act as shortcuts there."""
        rows: list[tuple[KeySpec, str, object]] = [
            (KeySpec.char(tool.shortcut), f"correction.points.tool.{tool.key}",
             lambda _e, key=tool.key: self._on_marker_tool_key(key))
            for tool in TOOLS
        ]
        rows.append((SPACE, "correction.points.toggle_finished", self._on_space_key))
        rows.append((CTRL_SPACE, "correction.points.toggle_finished_all", self._on_ctrl_space_key))
        return rows

    def _register_correction_hotkeys(self, bind) -> None:
        """Declare the app-level correction hotkeys (called from the central shortcut table).

        Args:
            bind: ``self._bind_runtime_shortcut`` - one binding per symbol and per
                digit, so each handler gets its concrete symbol/digit by closure
                (bw-gui handlers receive only the ``KeyEvent``).
        """
        common = {"modes": (UI_MODE_PREVIEW,), "allow_when_text_input": False, "applies_when": self._correction_hotkey_applies}
        for tool in (tool for group in TOOL_GROUPS for tool in group.tools):  # listed as on the tool bar
            bind(KeySpec.char(tool.shortcut), lambda _e, key=tool.key: self._on_marker_tool_key(key),
                 binding_id=f"correction.tool.{tool.key}", intent=UiIntent.CORRECTION_SELECT_MARKER_TOOL,
                 explains=KeyHelp(CORRECTION_TOOLS, tool.label), **common)
        for digit in DIGITS:
            bind(KeySpec.char(digit), lambda _e, digit=digit: self._on_digit_key(digit),
                 binding_id=f"correction.digit.{digit}", intent=UiIntent.CORRECTION_DIGIT_TO_POINTS,
                 explains=KeyHelp(CORRECTION, "Punkte eintippen; mit Abhakeliste: Erwartung abhaken" if digit == DIGITS[0] else "", "digits"), **common)
        for digit in CTRL_DIGITS:
            bind(KeySpec.parse(f"Ctrl+{digit}"), lambda _e, digit=digit: self._on_ctrl_digit_key(digit),
                 binding_id=f"correction.checklist_all.{digit}", intent=UiIntent.CORRECTION_CHECKLIST_ALL,
                 explains=KeyHelp(CORRECTION, "Erwartung bei allen nicht fertigen Abgaben abhaken" if digit == CTRL_DIGITS[0] else "", "all"), **common)
        bind(SPACE, self._on_space_key, binding_id="correction.toggle_finished",
             intent=UiIntent.CORRECTION_TOGGLE_FINISHED, explains=KeyHelp(CORRECTION, "Fertig korrigiert"), **common)
        bind(CTRL_SPACE, self._on_ctrl_space_key, binding_id="correction.toggle_finished_all",
             intent=UiIntent.CORRECTION_TOGGLE_FINISHED_ALL, explains=KeyHelp(CORRECTION, "Alle fertig"),
             **{**common, "applies_when": self._correction_ctrl_space_applies})
        bind(ENTER, self._on_enter_key, binding_id="correction.finish_and_go_on",
             intent=UiIntent.CORRECTION_FINISH_AND_GO_ON, explains=KeyHelp(CORRECTION, "Speichern, fertig und nächste Person"), **{**common, "applies_when": self._enter_applies})
