"""Window "Erwartungshorizont bearbeiten": text, points, kind; add and delete expectations of one task.

Shows Blattwerk's raw text (``*kursiv*``, ``$Formel$``), because that is
what is saved. The sum is recomputed while typing; "Speichern" stays locked
with the reason beside it until the draft is complete (`expectation_draft`).
Saving is the caller's job (``save``): what it refuses is shown here and the
input stays. The window closes after a successful save, or on Escape - with a
question if there are changes.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from korrektor.adapters.gui import blattwerk_texts as texts
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.expectation_editor_table import ExpectationTable
from korrektor.adapters.gui.local_keys import ACCEPT, bind_popup_table
from korrektor.adapters.gui.ui_intent_controller_expectation_edit import ExpectationSaveResult
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.blattwerk_catalog import CatalogTask, points_text
from korrektor.core.domain.blattwerk_edit_contract import EditView, TargetEdit
from korrektor.core.domain.expectation_draft import DraftCheck, cap_text_of, check_notes, check_rows, is_changed, rows_of
from korrektor.core.domain.expectation_horizon import OPTIONS

from bw_gui.dialogs import ScrollablePopupWindow
from bw_gui.runtime import on_resize, ui, widgets
from bw_gui.widgets import ScrollableFrame


class ExpectationEditor:
    """The editor window for one task (see module docstring).

    Args:
        master: Main window.
        theme_key: Active theme.
        task: The task's catalog entry (code, points, main task).
        view: Blattwerk's editing view of the `.kbw`.
        save: Saves the changed targets and says what came of it.
        on_saved: Called after a successful save, when the window is closed.
        key_context: ``hsm_contract`` and ``on_dispatch`` for `bind_popup_table`.
    """

    def __init__(
        self,
        master,
        *,
        theme_key: str | None,
        task: CatalogTask,
        view: EditView,
        save: Callable[[list[TargetEdit]], ExpectationSaveResult],
        on_saved: Callable[[], None],
        key_context: dict[str, Any],
    ) -> None:
        self._task, self._save, self._on_saved = task, save, on_saved
        self._entries = view.targets.get((task.code, False), ())
        self._note_entries = view.targets.get((task.task, True))
        self.popup = ScrollablePopupWindow(
            master, title=f"Erwartungshorizont {task.code} bearbeiten", geometry="940x620", minsize=(720, 420), theme_key=theme_key,
            scrollable=False, request_close_confirmation=self._may_close,
        )
        self._closing_after_save = False
        self._build_footer()
        self._build_body(view)
        bind_popup_table(
            self.popup, self.save_button, ((ACCEPT, "save", UiIntent.EXPECTATION_EDITOR_SAVE, self.save),),
            id_prefix="expectation_editor", alive=lambda: bool(self.popup.winfo_exists()), **key_context,
        )
        self.refresh()
        first = self.table.lines[0].text.text if self.table.lines else self.add_button
        first.focus_set()

    def _build_footer(self) -> None:
        """Fixed row below the scroll area: sum and reason on the left, buttons on the right."""
        footer = widgets.Frame(self.popup.content, padding=(12, 8))
        footer.pack(side=ui.BOTTOM, fill=ui.X)
        self.save_button = widgets.Button(footer, text="Speichern", style="Dialog.Action.Primary.TButton", command=self.save)
        self.save_button.pack(side=ui.RIGHT)
        widgets.Button(footer, text="Abbrechen", style="Dialog.TButton", command=self.popup._request_close).pack(side=ui.RIGHT, padx=(0, 8))
        self.sum_var, self.problem_var = ui.StringVar(value=""), ui.StringVar(value="")
        widgets.Label(footer, textvariable=self.sum_var).pack(anchor=ui.W)
        problem = widgets.Label(footer, textvariable=self.problem_var, style="Muted.TLabel", justify=ui.LEFT)
        problem.pack(anchor=ui.W, fill=ui.X)
        on_resize(problem, lambda event: problem.configure(wraplength=max(200, event.width - 12)))

    def _build_body(self, view: EditView) -> None:
        """The scrolling part: expectations, shared maximum of the options, notes of the whole task."""
        scroll = ScrollableFrame(self.popup.content)
        scroll.pack(fill=ui.BOTH, expand=True)
        body = widgets.Frame(scroll.content, padding=12)
        body.pack(fill=ui.BOTH, expand=True)
        widgets.Label(body, text=texts.EDIT_NOTATION_TEXT, style="Muted.TLabel").pack(anchor=ui.W, pady=(0, 6))
        self.table = ExpectationTable(body, rows_of(self._entries), view.kinds, on_change=self.refresh, on_accept=self.save)
        self.add_button = widgets.Button(body, text="+ Erwartung", command=self.table.add)
        self.add_button.pack(anchor=ui.W, pady=(6, 0))
        self._cap_row = widgets.Frame(body)
        self._cap_row.pack(fill=ui.X)
        self._cap_fields = widgets.Frame(self._cap_row)
        self.cap_var = ui.StringVar(value=cap_text_of(self._entries))
        self.cap_var.trace_add("write", lambda *_args: self.refresh())
        widgets.Label(self._cap_fields, text="Auswahl: zusammen höchstens").pack(side=ui.LEFT)
        widgets.Entry(self._cap_fields, textvariable=self.cap_var, width=6).pack(side=ui.LEFT, padx=6)
        widgets.Label(self._cap_fields, text="P").pack(side=ui.LEFT)
        self.notes: ExpectationTable | None = None
        if self._note_entries is not None:
            widgets.Label(body, text=f"Zur ganzen Aufgabe {self._task.task} (Hinweise ohne Punkte, gelten für alle Teile)", style="Muted.TLabel").pack(
                anchor=ui.W, pady=(18, 4))
            self.notes = ExpectationTable(body, rows_of(self._note_entries), None, on_change=self.refresh, on_accept=self.save)
            widgets.Button(body, text="+ Hinweis", command=self.notes.add).pack(anchor=ui.W, pady=(6, 0))

    def _checks(self) -> tuple[DraftCheck, DraftCheck | None]:
        """The checked draft: expectations and, for a task with subtasks, the notes of the whole task."""
        check = check_rows(self.table.rows(), self.cap_var.get(), self._task.points, self._entries)
        return check, None if self.notes is None else check_notes(self.notes.rows(), self._note_entries)

    def refresh(self) -> None:
        """After every change: sum, shared maximum, reason, lock of "Speichern"."""
        uses_options = any(row.role == OPTIONS for row in self.table.rows())
        if uses_options != bool(self._cap_fields.winfo_manager()):
            if uses_options:
                self._cap_fields.pack(anchor=ui.W, pady=(8, 0))
            else:
                self._cap_fields.pack_forget()
        check, notes = self._checks()
        self.sum_var.set(self._sum_text(check))
        if check.problem is not None:
            problem = self._row_message(check.problem, check.row)
        elif notes is not None and notes.problem is not None:
            problem = self._row_message(notes.problem, notes.row, notes=True)
        else:
            problem = ""
        self.problem_var.set(problem)
        self.save_button.state(["disabled" if problem else "!disabled"])

    def _sum_text(self, check: DraftCheck) -> str:
        """"Summe 3 von 3 P"; without points or with an unreadable line there is no sum."""
        if check.total is None:
            return "Summe –"
        maximum = f" von {points_text(self._task.points)}" if self._task.points is not None else ""
        return f"Summe {points_text(check.total)}{maximum} P"

    @staticmethod
    def _row_message(message: str, row: int | None, *, notes: bool = False) -> str:
        """``message`` with the line it is about ("Zeile 2: …")."""
        return message if row is None else f"{'Hinweis' if notes else 'Zeile'} {row + 1}: {message}"

    def edits(self) -> list[TargetEdit] | None:
        """The changed targets (empty = nothing changed), ``None`` while something is wrong."""
        check, notes = self._checks()
        if check.problem is not None or (notes is not None and notes.problem is not None):
            return None
        result = []
        if is_changed(check.items, self._entries):
            result.append(TargetEdit(self._task.code, False, check.items))
        if notes is not None and is_changed(notes.items, self._note_entries):
            result.append(TargetEdit(self._task.task, True, notes.items))
        return result

    def save(self) -> None:
        """"Speichern"/Ctrl+Enter: save and close; a refusal is shown and the input stays."""
        edits = self.edits()
        if edits is None:
            return
        if edits:
            result = self._save(edits)
            if result.problem is not None:
                notes = result.target is not None and result.target[1]
                self.problem_var.set(self._row_message(result.problem, result.position, notes=notes))
            if result.exam is None:
                return
        self._closing_after_save = True
        self.popup._request_close()
        if edits:
            self._on_saved()

    def _may_close(self) -> bool:
        """Ask before closing with unsaved changes (an unfinished draft counts as changed)."""
        return self._closing_after_save or self.edits() == [] or messagebox.askyesno(texts.EDIT_TITLE, "Änderungen verwerfen?")
