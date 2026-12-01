from __future__ import annotations

from collections.abc import Callable


class CommitGuard:
    """Runs the commit of an edit field at most once at a time (one instance per commit path).

    Edit fields of the main window commit on Enter and on focus loss
    (``<FocusOut>``). A rejected input shows a modal message dialog; the dialog
    takes the focus from the field while Tk keeps serving events, so the
    field's ``<FocusOut>`` calls the same commit again *inside* the first one
    and stacks a second, identical message (and so on for every further focus
    change). The guard ignores such a nested call.

    Shared contract of the guarded commits: they return ``False`` only if the
    input was rejected (a message was shown), ``True`` if it was saved or
    there was nothing to save. Enter handlers leave the field only on
    ``True``; after a rejection the focus stays there for correcting the
    input (leaving it would trigger ``<FocusOut>`` and the same message again).
    """

    def __init__(self) -> None:
        """Start idle (no commit running)."""
        self._running = False

    @property
    def running(self) -> bool:
        """``True`` while a guarded commit runs (tests, diagnostics)."""
        return self._running

    def run(self, commit: Callable[[], bool]) -> bool:
        """Run ``commit`` unless a commit of this guard is already running.

        Args:
            commit: The actual commit; returns ``False`` only after rejecting
                the input (see the class docstring).

        Returns:
            The result of ``commit``, or ``True`` for an ignored nested call
            (it rejected nothing itself; the running commit reports the
            outcome). The guard is released even if ``commit`` raises.
        """
        if self._running:
            return True
        self._running = True
        try:
            return commit()
        finally:
            self._running = False
