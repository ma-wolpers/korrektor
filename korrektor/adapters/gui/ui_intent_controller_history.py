from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from bw_gui.files import atomic_write_bytes, delete_file, query, read_bytes
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.undo import HistoryAction, StepPart, UndoHistory, UndoScope
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.step_place import StepPlace


@dataclass(frozen=True)
class _Direction:
    """Everything in which undo and redo differ."""

    title: str
    done: str
    nothing: str
    peek: Callable[[UndoHistory], HistoryAction | None]
    run: Callable[[UndoHistory], HistoryAction | None]


_UNDO = _Direction("Rückgängig", "Rückgängig", "Nichts zum Rückgängigmachen", UndoHistory.peek_undo_action, UndoHistory.undo)
_REDO = _Direction("Wiederholen", "Wiederholt", "Nichts zum Wiederholen", UndoHistory.peek_redo_action, UndoHistory.redo)


class UiIntentControllerHistoryMixin:
    """Undo/redo for keys and menu, and recording of the app-wide steps."""

    def use_undo_scope(self, scope: Callable[[], UndoScope | None]) -> None:
        """Ask ``scope`` before every undo/redo which steps the open view allows (``None`` = the app-wide history alone).

        It is asked each time instead of being told on entering and leaving a
        view, so there is no second state that could be out of date.
        """
        self._undo_scope = scope

    def _next_step(self, direction: _Direction) -> tuple[UndoHistory, HistoryAction] | None:
        """The one decision what undo/redo does next: ``(history, its newest step)``, ``None`` = nothing.

        Keys, menu entries and their labels all come from here.
        """
        scope = self._undo_scope()
        shared = self._deps.undo_history
        action = direction.peek(shared)
        if scope is None:
            return None if action is None else (shared, action)
        if scope.blocked_text:
            return None
        own = direction.peek(scope.history)
        if own is not None:
            return scope.history, own
        return (shared, action) if action is not None and scope.reaches(action) else None

    def can_undo(self) -> bool:
        return self._next_step(_UNDO) is not None

    def can_redo(self) -> bool:
        return self._next_step(_REDO) is not None

    def undo_label(self) -> str | None:
        return self._label_of_next(_UNDO)

    def redo_label(self) -> str | None:
        return self._label_of_next(_REDO)

    def _label_of_next(self, direction: _Direction) -> str | None:
        """Name of the step undo/redo would run now (menu text)."""
        step = self._next_step(direction)
        return None if step is None else self._step_text(step[1])

    def _step_text(self, action: HistoryAction) -> str:
        """What the step did and where: "Punkte gesetzt (Anna, 1A)".

        The one text for status line, menu and questions. A step of an exam that is
        not open names the exam first, since nothing on the screen shows it.
        """
        place = action.place
        if place is None:
            return action.description
        exam, is_open = self._app.open_exam(), True
        if exam is None or exam.exam_id != place.exam_id:
            exam, is_open = self._stored_exam(place.exam_id), False
        if exam is None:
            return action.description
        where = ", ".join(part for part in ("" if is_open else f"„{exam.exam_name}“", place.text(exam)) if part)
        return f"{action.description} ({where})" if where else action.description

    def _stored_exam(self, exam_id: str) -> ExamProject | None:
        """The exam with this id from its folder, ``None`` if it cannot be read (then a text does without it)."""
        exam_file = self._deps.exam_repository.exam_file_for_id(exam_id)
        try:
            return None if exam_file is None else self._deps.exam_repository.load_exam(exam_file)
        except (ValueError, OSError):
            return None

    def undo(self) -> bool:
        """Undo the newest step the open view allows; ``False`` if there is none, it was declined or it failed."""
        return self._run_next(_UNDO)

    def redo(self) -> bool:
        """Redo the newest undone step the open view allows; same result as `undo`."""
        return self._run_next(_REDO)

    def _run_next(self, direction: _Direction) -> bool:
        """Run `_next_step`, or say that there is none."""
        step = self._next_step(direction)
        if step is None:
            self._app.set_status(self._nothing_text(direction))
            return False
        return self._run_until(direction, step[1])

    def undoable_steps(self, limit: int | None = None) -> list[tuple[HistoryAction, str]]:
        """The next steps undo would take back in the open exam with their names, the newest first.

        Ends before a step that lies outside of it (another exam, an exam created or deleted): nobody
        should take that back unseen among others. Undo itself still reaches it, one step at a time.
        """
        exam, steps = self._app.open_exam(), []
        if exam is None or self._undo_scope() is not None:
            return []
        for action in self._deps.undo_history.newest(limit):
            if action.context != "content" or (action.place is not None and action.place.exam_id != exam.exam_id):
                break
            steps.append((action, self._step_text(action)))
        return steps

    def undo_through(self, last: HistoryAction) -> bool:
        """Undo everything up to and including ``last``, one of `undoable_steps`; ``True`` if it got that far."""
        if not any(action is last for action, _text in self.undoable_steps()):
            self._app.set_status("Dieser Schritt lässt sich nicht mehr auf einmal zurücknehmen")
            return False
        return self._run_until(_UNDO, last)

    def _run_until(self, direction: _Direction, last: HistoryAction) -> bool:
        """Run steps up to and including ``last``, then refresh the view once, go to the place of the last one and name it.

        Stops where the user declines a question or a step fails; what was done until then stays done and
        is shown. All steps need the same refresh: one alone does, and `undoable_steps` lists only such.
        """
        done: list[HistoryAction] = []
        while not (done and done[-1] is last) and (step := self._next_step(direction)) is not None and self._run_step(direction, *step):
            done.append(step[1])
        if not done:
            return False
        self._refresh_after_history_action(context=done[-1].context)
        place = next((action.place for action in reversed(done) if action.place is not None), None)
        if place is not None:
            self._app.show_step_place(place)
        name = self._step_text(done[-1])
        self._app.set_status(f"{direction.done}: {name}" if len(done) == 1 else f"{direction.done}: {len(done)} Schritte, zuletzt {name}")
        return done[-1] is last

    def _run_step(self, direction: _Direction, history: UndoHistory, action: HistoryAction) -> bool:
        """Run the newest step of ``history``: ask first where needed, report a failure. ``False``: it was not run."""
        question = self._question_before(direction, history, action)
        if question is not None and not messagebox.askyesno(direction.title, question):
            return False
        try:
            direction.run(history)
        except Exception as exc:
            messagebox.showerror(f"{direction.title} nicht möglich", str(exc))
            return False
        return True

    def _nothing_text(self, direction: _Direction) -> str:
        """Status text if there is no step: why, or in which view there is none."""
        scope = self._undo_scope()
        if scope is None:
            return direction.nothing
        return scope.blocked_text or f"{direction.nothing} {scope.place}"

    def _question_before(self, direction: _Direction, history: UndoHistory, action: HistoryAction) -> str | None:
        """What to ask before running ``action``, ``None`` = run it at once.

        Asked is what the step itself wants confirmed (``confirm_text``), and
        every app-wide step reached from a view with own steps: there the key
        usually means the own steps, so this one may be a slip.
        """
        beyond_own_steps = self._undo_scope() is not None and history is self._deps.undo_history
        if not beyond_own_steps:
            return action.confirm_text
        return f"{direction.title}: {self._step_text(action)}\n\n{action.confirm_text or 'Fortfahren?'}"

    def _refresh_after_history_action(self, *, context: str) -> None:
        """Refresh the UI after an undo/redo, using the strategy the action's `context` calls for.

        `"lifecycle"` (exam created/deleted, index dir changed) keeps the
        previous behaviour: a full navigation reset back to the
        overview/detail hub via `sync_current_exam_from_repository()`, since
        the exam identity itself changed. `"content"` (the default - every
        mutation on an already-open exam: annotations, scores, regions, ...)
        instead reloads the exam data in place without resetting the active
        mode/view/selection, via `_refresh_exam_content_in_place()` - see
        that method's docstring for what is and isn't preserved.
        `"scan_edits"` (pending edits of the Scan-Werkstatt, no file changed)
        only draws the Werkstatt again.
        """
        if context == "scan_edits":
            self._app.refresh_scan_edits()
            return
        self.refresh_exam_overview()
        if context == "lifecycle":
            self._app.sync_current_exam_from_repository()
        else:
            self._app.refresh_exam_content_in_place()

    def _record_history_action(
        self,
        *,
        description: str,
        undo,
        redo,
        context: str = "content",
        confirm_text: str | None = None,
        scan_exam_id: str | None = None,
        drafts_only: bool = False,
        place: StepPlace | None = None,
    ) -> None:
        """Push one step onto the app-wide history; the arguments are the fields of `HistoryAction`."""
        self._deps.undo_history.push(
            HistoryAction(
                description=description,
                undo=undo,
                redo=redo,
                context=context,
                confirm_text=confirm_text,
                scan_exam_id=scan_exam_id,
                drafts_only=drafts_only,
                place=place,
            )
        )

    def record_draft_step(self, description: str, part: StepPart) -> None:
        """Record a change of an open Zuschnitt draft the window has already made (no file involved)."""
        self._record_history_action(description=description, undo=part.undo, redo=part.redo, drafts_only=True)

    def forget_draft_steps(self) -> None:
        """The open drafts are gone (exam closed or changed): drop their steps, saved regions keep theirs."""
        self._deps.undo_history.discard(lambda action: action.drafts_only)

    @staticmethod
    def _read_bytes_or_none(path: Path) -> bytes | None:
        """Exact content of ``path`` for an undo snapshot, ``None`` if there is no such file."""
        if not query.exists(path):
            return None
        return read_bytes(path)

    @staticmethod
    def _restore_bytes(path: Path, content: bytes | None) -> None:
        """Put a snapshot of `_read_bytes_or_none` back byte for byte (``None`` = remove the file)."""
        if content is None:
            delete_file(path, missing_ok=True)
            return
        atomic_write_bytes(path, content)

    def _write_exam_payload(self, exam_file: Path, payload: dict[str, object]) -> None:
        """Write a full exam snapshot for undo/redo (atomic, folder file, re-registers the exam)."""
        self._deps.exam_repository.write_exam_payload(exam_file, payload)

    def _record_exam_payload_action(
        self,
        *,
        description: str,
        exam_id: str,
        before_payload: dict[str, object],
        after_payload: dict[str, object],
        context: str = "content",
        beside: StepPart | None = None,
        first: StepPart | None = None,
        place: StepPlace | None = None,
    ) -> None:
        """Push one undo/redo entry that replays the given exam JSON snapshots.

        `before_payload`/`after_payload` must already be independent snapshots
        (e.g. a fresh `ExamProject.to_dict()` call) — `to_dict()` recursively
        builds new dicts/lists of primitive values with no references back to
        the live exam object, so callers must not deep-copy them again before
        passing them in here.

        `context` defaults to `"content"` (the exam stays open, only its data
        changed) since every current caller of this method mutates an
        already-open exam's content — see `HistoryAction.context` for what
        the two values mean.

        `beside` runs after the file was written, in both directions: an open
        draft that became a region with this step comes back on undo. `first`
        runs before it and may refuse the whole step (`StepPart.before`).

        `place` is where the correction made the change (`HistoryAction.place`).
        """
        # The snapshot itself says where the exam lives (folder_path is always
        # the folder the exam was loaded from), so no registry lookup is needed.
        exam_file = self._deps.exam_repository.exam_file_for_folder(Path(str(after_payload["folder_path"])))

        def write(payload: dict[str, object], also: Callable[[], None] | None) -> None:
            self._write_exam_payload(exam_file, payload)
            if also is not None:
                also()

        step = StepPart(
            undo=lambda: write(before_payload, beside and beside.undo),
            redo=lambda: write(after_payload, beside and beside.redo),
        )
        if first is not None:
            step = first.before(step)
        self._record_history_action(description=description, undo=step.undo, redo=step.redo, context=context, place=place)
