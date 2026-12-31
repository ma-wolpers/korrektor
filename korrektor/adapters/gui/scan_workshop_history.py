"""Undo/redo steps of the pending Scan-Werkstatt edits (Tk-free, unit-tested).

Pending edits live only in a `ScanWorkshopSession`, so their steps do too: the
session owns an `UndoHistory` of its own (``session.history``), and both end
together. The app-wide history never sees these steps; which of the two Strg+Z
uses is decided in one place, `UiIntentControllerHistoryMixin._next_step`.

`undo_step` marks the session methods that edit. It compares the content before
and after the call, so a key press without effect (locked person, page already
at the end) never becomes a step that seems to do nothing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import wraps
from typing import TYPE_CHECKING, ParamSpec, TypeVar

from korrektor.adapters.undo import HistoryAction
from korrektor.core.domain.scan_page_order import PageKey
from korrektor.infrastructure.pdf.page_editing import PageEdit

if TYPE_CHECKING:
    from korrektor.adapters.gui.scan_workshop_session import ScanWorkshopSession

_Params = ParamSpec("_Params")
_Result = TypeVar("_Result")


@dataclass(frozen=True)
class ScanEditSnapshot:
    """All pending edits of a session at one moment, independent of it (copies).

    Two snapshots are equal if the *edits* are equal. ``place`` (person index,
    position, Superseite) is not compared: moving through the pages is no edit.
    It is kept so that undo and redo can show the page they change.
    """

    pages: dict[str, tuple[tuple[PageKey, ...], dict[PageKey, PageEdit]]]
    """``{pdf: (order, edits)}``."""
    notes: dict[str, dict[PageKey, str]]
    slot_of: dict[str, dict[PageKey, int]]
    copy_of: dict[str, dict[int, int]]
    slot_order: tuple[int, ...]
    place: tuple[int, int, bool] = field(compare=False)

    @classmethod
    def of(cls, session: "ScanWorkshopSession") -> "ScanEditSnapshot":
        """Copy the edits of ``session``; persons without notes or Grundseiten are left out, so an empty entry is no difference."""
        return cls(
            pages={pdf: (tuple(state.order), dict(state.edits)) for pdf, state in session.states.items()},
            notes={pdf: dict(notes) for pdf, notes in session.notes.items() if notes},
            slot_of={pdf: dict(slots) for pdf, slots in session.slot_of.items() if slots},
            copy_of={pdf: dict(copies) for pdf, copies in session.copy_of.items() if copies},
            slot_order=tuple(session.slot_order),
            place=(session.student_index, session.position, session.superpage),
        )

    def restore(self, session: "ScanWorkshopSession") -> None:
        """Put these edits back into ``session`` and show the place; the snapshot stays usable (copies again)."""
        for pdf, (order, edits) in self.pages.items():
            session.states[pdf].order = list(order)
            session.states[pdf].edits = dict(edits)
        session.notes = {pdf: dict(notes) for pdf, notes in self.notes.items()}
        session.slot_of = {pdf: dict(slots) for pdf, slots in self.slot_of.items()}
        session.copy_of = {pdf: dict(copies) for pdf, copies in self.copy_of.items()}
        session.slot_order = list(self.slot_order)
        session.student_index, session.position, session.superpage = self.place


def undo_step(description: str) -> Callable[[Callable[_Params, _Result]], Callable[_Params, _Result]]:
    """Decorator for an editing method of `ScanWorkshopSession`: one call that changes something = one undo step.

    A method that raises records nothing. Decorated methods must not call each
    other, that would record one action twice.

    Args:
        description: What the user did, as shown in the menu and status line ("Rückgängig: Drehung").
    """

    def decorate(method: Callable[_Params, _Result]) -> Callable[_Params, _Result]:
        @wraps(method)
        def recorded(*args: _Params.args, **kwargs: _Params.kwargs) -> _Result:
            session: ScanWorkshopSession = args[0]
            before = ScanEditSnapshot.of(session)
            result = method(*args, **kwargs)
            after = ScanEditSnapshot.of(session)
            if after != before:
                session.history.push(
                    HistoryAction(
                        description=description,
                        undo=lambda: before.restore(session),
                        redo=lambda: after.restore(session),
                        context="scan_edits",
                    )
                )
            return result

        return recorded

    return decorate
