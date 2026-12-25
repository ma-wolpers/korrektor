"""Which steps undo/redo may touch while a view keeps unsaved edits of its own."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .history import HistoryAction, UndoHistory


@dataclass(frozen=True)
class UndoScope:
    """What Strg+Z/Strg+Y mean in the view that is open now.

    The steps of the view (``history``) come first. Only when it has none left,
    the newest step of the app-wide history is offered - and only if
    ``reaches`` allows it, so a key pressed by mistake never undoes something
    that has nothing to do with the view.
    """

    history: UndoHistory
    """Steps of the view's unsaved edits."""
    reaches: Callable[[HistoryAction], bool]
    """Whether a step of the app-wide history may be undone/redone from here (always asked first)."""
    place: str
    """Where the user is, for "Nichts zum Rückgängigmachen <place>"."""
    blocked_text: str | None = None
    """If set, nothing can be undone or redone now, and this is what the status line says."""
