"""The field "Notiz zur ganzen Aufgabe": one note on a whole task, the same in the correction and in the evaluation.

The editor knows which task its text belongs to. Saving therefore never asks what is shown at that
moment, and showing another task stores the old text first; no caller can write it to the wrong task.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from korrektor.adapters.gui.commit_guard import CommitGuard
from korrektor.adapters.gui.local_keys import ACCEPT, ESCAPE, bind_widget_keys
from korrektor.core.domain.task_notes import TaskNote

from bw_gui.contracts.events import EventResult
from bw_gui.runtime import on_focus_change, ui, widgets
from bw_gui.widgets import Checkbox, WrappedTextField

_LINES = 3
_REQUEST_CHARS = 20
"""The field asks for little and fills what it gets: the correction's column is as wide as its content asks for."""


class TaskNoteEditor:
    """A text of a few lines and the box "für die Klasse", in ``frame``.

    It saves when the text loses the focus, with Ctrl+Enter or Escape, and with a click on the box.
    """

    def __init__(self, parent: Any, *, store: Callable[[str, TaskNote], bool], leave: Callable[[], object], hover_help: Callable[..., object], style: str = "TFrame") -> None:
        """Build the empty field.

        Args:
            parent: Parent widget; the caller places ``frame``.
            store: Stores the note of a task as one undo step; ``False`` if that failed (the user was told).
            leave: Takes the focus out of the field after Ctrl+Enter or Escape.
            hover_help: Attaches a tooltip (``_attach_hover_help`` of the window).
            style: Frame style of the surface it stands on, so that it is no box of its own there.
        """
        self._store = store
        self._leave = leave
        self._guard = CommitGuard()
        self._code: str | None = None
        self._saved = TaskNote()
        self._for_class_var = ui.BooleanVar(value=False)
        self.frame = widgets.Frame(parent, style=style)
        title = widgets.Label(self.frame, text="Notiz zur ganzen Aufgabe", style="Muted.TLabel")
        title.pack(anchor=ui.W)
        hover_help(title, label="Notiz für dich zu dieser Aufgabe, nicht zu einer Person. Du findest sie in der Korrektur und in der Auswertung")
        self.field = WrappedTextField(self.frame, height=_LINES)
        self.field.text.configure(width=_REQUEST_CHARS)
        self.field.pack(fill=ui.X, pady=(2, 0))
        self.for_class_box = Checkbox(self.frame, text="für die Klasse", variable=self._for_class_var, on_select=lambda _on: self.save())
        self.for_class_box.pack(anchor=ui.W, pady=(2, 0))
        hover_help(self.for_class_box, label="Der Text steht auch auf der Feedbackseite, bei allen derselbe")
        on_focus_change(self.field.text, on_lost=lambda _event: self.save())
        bind_widget_keys(self.field.text, ((ACCEPT, "task_note.commit", self._on_done), (ESCAPE, "task_note.escape", self._on_done)))

    def show(self, code: str | None, note: TaskNote) -> None:
        """Show the note of this task (``None``: no task).

        Another task first saves what was typed for the old one. The same task with the same note
        changes nothing, so a text being typed survives a redraw and a change of person.
        """
        if code != self._code:
            self.save()
        elif note == self._saved:
            return
        self._code, self._saved = code, note
        self.field.load(note.text)
        self._for_class_var.set(note.for_class)

    def discard(self) -> None:
        """Forget task and text without saving (the exam is closed)."""
        self._code, self._saved = None, TaskNote()
        self.field.load("")
        self._for_class_var.set(False)

    def save(self) -> bool:
        """Store what is typed; ``False`` only if that failed (`CommitGuard` contract)."""
        return self._guard.run(self._save_once)

    def has_focus(self) -> bool:
        """Whether the user is writing here, so that arrows and Entf belong to the text."""
        return self.field.text.focus_get() is self.field.text

    def _save_once(self) -> bool:
        text = self.field.get()
        note = TaskNote(text, bool(text) and self._for_class_var.get())  # a box ticked first waits for its text
        if self._code is None or note == self._saved:
            return True
        if not self._store(self._code, note):
            return False
        self._saved = note
        return True

    def _on_done(self, _event: object) -> EventResult:
        """Ctrl+Enter/Escape: save and leave the field; used up here, or Escape would close the window as well."""
        if self.save():
            self._leave()
        return EventResult.HANDLED
