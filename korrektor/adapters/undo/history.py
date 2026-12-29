from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Callable

from korrektor.core.domain.step_place import StepPlace


@dataclass(frozen=True, slots=True)
class StepPart:
    """Undo and redo of one change that lives outside the exam file (an open Zuschnitt draft, the linked `.kbw`).

    It is a step of its own (`record_draft_step`) or goes along with a change
    of the exam file in one step: after it (``beside`` of
    `_record_exam_payload_action`) or, if it may refuse, before it (`before`).
    """

    undo: Callable[[], None]
    redo: Callable[[], None]

    @classmethod
    def joined(cls, parts: Sequence[StepPart]) -> StepPart:
        """Several changes as one, undone in reverse order."""

        def run_all(steps: list[Callable[[], None]]) -> None:
            for step in steps:
                step()

        return cls(undo=lambda: run_all([part.undo for part in reversed(parts)]), redo=lambda: run_all([part.redo for part in parts]))

    def before(self, rest: StepPart) -> StepPart:
        """This part first, then ``rest``, in both directions: all or nothing.

        For a part that may refuse (the file was changed by another program):
        it raises before anything else changed. If ``rest`` fails, this part is
        taken back, so the same step can be tried again.
        """

        def run(first: Callable[[], None], back: Callable[[], None], then: Callable[[], None]) -> None:
            first()
            try:
                then()
            except Exception:
                back()
                raise

        return StepPart(undo=lambda: run(self.undo, self.redo, rest.undo), redo=lambda: run(self.redo, self.undo, rest.redo))


@dataclass(slots=True)
class HistoryAction:
    """One undo/redo-capable entry on the session-local history stack.

    `context` tells the caller *how the UI should be refreshed* after this
    action is undone/redone - it is not a general classification of history
    action kinds, only a three-way switch:
    - "content": the currently open exam's identity is unchanged, only its
      content mutated (annotations, scores, regions, ...). The caller should
      reload the exam data in place and keep the active mode/view/selection
      intact (see `UiIntentControllerHistoryMixin._refresh_after_history_action`).
    - "lifecycle": the exam's identity itself changed (created/deleted) or
      the index directory changed - the previous full-navigation-reset
      refresh (back to the overview/detail hub) is still correct here.
    - "scan_edits": only pending edits of the open Scan-Werkstatt changed, no
      file. Nothing is reloaded, the Werkstatt is just drawn again.
    Defaults to "content" because that is the common case: every mutation on
    an already-open exam.
    """

    description: str
    undo: Callable[[], None]
    redo: Callable[[], None]
    context: str = "content"
    confirm_text: str | None = None
    """If set, the controller asks this (yes/no) before undoing or redoing - e.g. Scan-Werkstatt
    actions that swap PDF files. Declining leaves both stacks unchanged."""
    scan_exam_id: str | None = None
    """Set to the ``exam_id`` if the step was made in the Scan-Werkstatt of that exam and leaves its person
    list alone: such a step can also be undone from within the Werkstatt (`UndoScope.reaches`)."""
    drafts_only: bool = False
    """The step changed only open Zuschnitt drafts, which exist in the window alone; it is dropped
    together with them (`UndoHistory.discard`)."""
    place: StepPlace | None = None
    """Where in the exam a step of the correction was made; undo and redo name it and go there. ``None`` for
    everything that has no such place (exam details, Zuschnitt, grading scale, ...)."""


class UndoHistory:
    """Session-local undo/redo stack for content mutations."""

    def __init__(self, *, max_entries: int = 200) -> None:
        self._max_entries = max(1, int(max_entries))
        self._undo_stack: list[HistoryAction] = []
        self._redo_stack: list[HistoryAction] = []
        self.on_change: Callable[[], None] | None = None
        """Told after every change of the steps, for a view that lists them. It may only note that it has to
        draw itself again: whoever recorded the step is still at work."""

    def push(self, action: HistoryAction) -> None:
        self._undo_stack.append(action)
        self._redo_stack.clear()
        if len(self._undo_stack) > self._max_entries:
            self._undo_stack = self._undo_stack[-self._max_entries :]
        self._changed()

    def discard(self, belongs: Callable[[HistoryAction], bool]) -> None:
        """Drop every step (undo and redo) for which ``belongs`` is true - what it changed no longer exists."""
        self._undo_stack = [action for action in self._undo_stack if not belongs(action)]
        self._redo_stack = [action for action in self._redo_stack if not belongs(action)]
        self._changed()

    def newest(self, limit: int | None = None) -> list[HistoryAction]:
        """The steps `undo()` would run one after another, at most ``limit`` (``None``: all)."""
        return self._undo_stack[::-1][:limit]

    def can_undo(self) -> bool:
        return bool(self._undo_stack)

    def can_redo(self) -> bool:
        return bool(self._redo_stack)

    def peek_undo(self) -> str | None:
        if not self._undo_stack:
            return None
        return self._undo_stack[-1].description

    def peek_redo(self) -> str | None:
        if not self._redo_stack:
            return None
        return self._redo_stack[-1].description

    def peek_undo_action(self) -> HistoryAction | None:
        """The action `undo()` would run next, without running it."""
        return self._undo_stack[-1] if self._undo_stack else None

    def peek_redo_action(self) -> HistoryAction | None:
        """The action `redo()` would run next, without running it."""
        return self._redo_stack[-1] if self._redo_stack else None

    def undo(self) -> HistoryAction | None:
        """Pop and run the top undo action, returning it (or None if the stack is empty).

        Returns the whole `HistoryAction` (not just its description) so
        callers can branch on `.context` to decide how to refresh the UI
        afterwards, without a second lookup.
        """
        if not self._undo_stack:
            return None
        action = self._undo_stack.pop()
        try:
            action.undo()
        except Exception:
            self._undo_stack.append(action)  # a failed undo must not lose the action
            raise
        self._redo_stack.append(action)
        self._changed()
        return action

    def redo(self) -> HistoryAction | None:
        """Pop and run the top redo action, returning it (or None if the stack is empty)."""
        if not self._redo_stack:
            return None
        action = self._redo_stack.pop()
        try:
            action.redo()
        except Exception:
            self._redo_stack.append(action)
            raise
        self._undo_stack.append(action)
        self._changed()
        return action

    def _changed(self) -> None:
        """Tell the listener."""
        if self.on_change is not None:
            self.on_change()
