"""Rows of the expectation editor: one line per expectation, everything as typed (`DraftRow`).

A grid of bw-gui/ttk widgets inside the window's scroll area; no checking
here (`core/domain/expectation_draft`). The text field grows with its text up to
`_MAX_LINES`, so a normal expectation is visible as a whole. Tab moves to the
next field instead of inserting a tab stop.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from korrektor.adapters.gui.local_keys import ACCEPT, FIELD_NEXT, FIELD_PREVIOUS, bind_widget_keys
from korrektor.core.domain.blattwerk_edit_contract import KindChoice
from korrektor.core.domain.expectation_draft import DraftRow, path_letters
from korrektor.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, SHARED

from bw_gui.contracts.events import EventResult
from bw_gui.runtime import on_combobox_select, on_resize, on_text_modified, ui, widgets
from bw_gui.widgets import WrappedTextField

_MAX_LINES = 10
_NO_KIND = "–"
_ROLE_LABELS = {SHARED: "immer", OPTIONS: "Auswahl", DEDUCTIONS: "Abzug"}
_HEADINGS = ("Text", "Punkte", "Zählt", "Art", "")


def count_label(role: str, path: str | None = None) -> str:
    """How an expectation counts, as the column "Zählt" shows it ("immer", "Weg a", "Auswahl", "Abzug")."""
    return f"Weg {path}" if role == PATH else _ROLE_LABELS[role]


@dataclass(slots=True)
class _RowWidgets:
    """Widgets and variables of one line; the value columns are ``None`` in a table of notes."""

    source: DraftRow
    text: WrappedTextField
    remove: widgets.Button
    points_var: ui.StringVar | None = None
    points: widgets.Entry | None = None
    count_var: ui.StringVar | None = None
    count: widgets.Combobox | None = None
    kind_var: ui.StringVar | None = None
    kind: widgets.Combobox | None = None

    def cells(self) -> list:
        """The widgets of the line from left to right."""
        return [cell for cell in (self.text, self.points, self.count, self.kind, self.remove) if cell is not None]


class ExpectationTable:
    """The editable lines of one target.

    Args:
        parent: Frame the table packs its own grid into.
        rows: The current expectations.
        kinds: Kinds to choose from; ``None`` = a table of notes (text only).
        on_change: Called after every change of any line.
        on_accept: Ctrl+Enter in a text field (Tk would insert a line break first).
    """

    def __init__(
        self, parent, rows: Sequence[DraftRow], kinds: Sequence[KindChoice] | None, *, on_change: Callable[[], None], on_accept: Callable[[], None]
    ) -> None:
        self._frame = widgets.Frame(parent)
        self._frame.pack(fill=ui.X)
        self._frame.columnconfigure(0, weight=1)
        self._kinds = None if kinds is None else tuple(kinds)
        self._on_change = on_change
        self._on_accept = on_accept
        self._lines: list[_RowWidgets] = []
        self._next_grid_row = 1
        headings = _HEADINGS if kinds is not None else ()
        for column, heading in enumerate(headings):
            widgets.Label(self._frame, text=heading, style="Muted.TLabel").grid(row=0, column=column, sticky=ui.W, padx=(0, 8))
        for row in rows:
            self._append(row)
        self._refresh_paths()

    @property
    def lines(self) -> tuple[_RowWidgets, ...]:
        """The lines in order, for the window's messages and for tests."""
        return tuple(self._lines)

    def rows(self) -> list[DraftRow]:
        """Every line as typed."""
        return [self._row_of(line) for line in self._lines]

    def add(self) -> None:
        """Append an empty line and put the cursor into its text."""
        line = self._append(DraftRow())
        self._refresh_paths()
        line.text.text.focus_set()
        self._on_change()

    def _append(self, row: DraftRow) -> _RowWidgets:
        """Build the widgets of one line at the end."""
        text = WrappedTextField(self._frame, height=1)
        text.load(row.text)
        line = _RowWidgets(row, text, widgets.Button(self._frame, text="×", width=3, command=lambda: self._remove(line)))
        if self._kinds is not None:
            line.points_var = ui.StringVar(value=row.points)
            line.points = widgets.Entry(self._frame, textvariable=line.points_var, width=6)
            line.points_var.trace_add("write", lambda *_args: self._on_change())
            line.count_var = ui.StringVar(value=count_label(row.role, row.path))
            line.count = widgets.Combobox(self._frame, textvariable=line.count_var, state="readonly", width=9)
            on_combobox_select(line.count, lambda _change: self._changed_way())
            labels = {kind.key: kind.label for kind in self._kinds}
            line.kind_var = ui.StringVar(value=labels.get(row.kind, _NO_KIND))
            line.kind = widgets.Combobox(self._frame, textvariable=line.kind_var, state="readonly", width=18, values=(_NO_KIND, *labels.values()))
            on_combobox_select(line.kind, lambda _change: self._on_change())
        for column, cell in enumerate(line.cells()):
            cell.grid(row=self._next_grid_row, column=column, sticky=ui.EW if cell is text else ui.NW, padx=(0, 8), pady=2)
        self._next_grid_row += 1
        self._lines.append(line)
        bind_widget_keys(text.text, (
            (ACCEPT, "expectation_editor.text.save", lambda _event: self._handled(self._on_accept)),
            (FIELD_NEXT, "expectation_editor.text.next", lambda _event: self._handled(lambda: text.text.tk_focusNext().focus_set())),
            (FIELD_PREVIOUS, "expectation_editor.text.previous", lambda _event: self._handled(lambda: text.text.tk_focusPrev().focus_set())),
        ))
        on_text_modified(text.text, lambda _text: self._changed_text(line))
        on_resize(text.text, lambda _event: self._fit(line))
        return line

    @staticmethod
    def _handled(action: Callable[[], object]) -> EventResult:
        """Run ``action`` and keep the key from the text field."""
        action()
        return EventResult.HANDLED

    def _remove(self, line: _RowWidgets) -> None:
        """"×": take the line out of the draft (nothing is saved yet)."""
        self._lines.remove(line)
        for cell in line.cells():
            cell.destroy()
        self._refresh_paths()
        self._on_change()

    def _changed_text(self, line: _RowWidgets) -> None:
        self._fit(line)
        self._on_change()

    def _changed_way(self) -> None:
        self._refresh_paths()
        self._on_change()

    @staticmethod
    def _fit(line: _RowWidgets) -> None:
        """Height = displayed lines of the text, at most `_MAX_LINES`."""
        text = line.text.text
        counted = text.count("1.0", "end", "update", "displaylines")
        shown = counted[-1] if isinstance(counted, tuple) else counted
        height = max(1, min(_MAX_LINES, shown or 1))
        if int(text.cget("height")) != height:
            text.configure(height=height)

    def _refresh_paths(self) -> None:
        """Offer every used way and the next free one in all lines."""
        if self._kinds is None:
            return
        ways = [count_label(PATH, letter) for letter in path_letters(self.rows())]
        for line in self._lines:
            line.count.configure(values=(_ROLE_LABELS[SHARED], *ways, _ROLE_LABELS[OPTIONS], _ROLE_LABELS[DEDUCTIONS]))

    def _row_of(self, line: _RowWidgets) -> DraftRow:
        """One line as typed."""
        text = line.text.get()
        if self._kinds is None:
            return DraftRow(text, index=line.source.index)
        shown = line.count_var.get()
        role = next((key for key, label in _ROLE_LABELS.items() if label == shown), PATH)
        kind = next((kind.key for kind in self._kinds if kind.label == line.kind_var.get()), None)
        return DraftRow(text, line.points_var.get(), role, shown.rsplit(" ", 1)[-1] if role == PATH else None, kind, line.source.index)
