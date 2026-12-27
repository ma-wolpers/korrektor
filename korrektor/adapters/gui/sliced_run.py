"""A long analysis on the UI thread, in slices: the window stays responsive and Esc can stop it.

PyMuPDF is not thread-safe, so page analyses (Auto-Justierung of the
Scan-Werkstatt, "Aufgaben erkennen" in the Zuschnitt) are generators that must
run on the UI thread. `SlicedRun` advances one for up to `_SLICE_SECONDS` per Tk
``after`` tick.

Contract (binding):

- ``on_progress`` gets the last value yielded in a slice, ``on_done`` the
  generator's return value, ``on_failed`` an exception raised in it. Exactly one
  of ``on_done``/``on_failed`` is called, at the end - neither after `cancel`.
- The first slice runs inside `start`, so the callbacks may come before it
  returns: the owner stores the run first, then starts it.
- A callback may cancel the run or start another one.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Generator
from typing import Any

_SLICE_SECONDS = 0.05


class SlicedRun:
    """One running analysis. ``widget`` lends its ``after``; it must outlive the run or `cancel` must be called before."""

    def __init__(
        self,
        widget: Any,
        generator: Generator[Any, None, Any],
        *,
        on_progress: Callable[[Any], None],
        on_done: Callable[[Any], None],
        on_failed: Callable[[Exception], None],
    ) -> None:
        self._widget, self._generator = widget, generator
        self._on_progress, self._on_done, self._on_failed = on_progress, on_done, on_failed
        self._after_id: str | None = None
        self._stopped = False

    def start(self) -> None:
        """Run the first slice and schedule the rest."""
        self._tick()

    def cancel(self) -> None:
        """Stop for good; no callback follows."""
        self._stopped = True
        if self._after_id is not None:
            self._widget.after_cancel(self._after_id)
            self._after_id = None
        self._generator.close()

    def _tick(self) -> None:
        """One slice: finish, fail or schedule the next tick."""
        self._after_id = None
        deadline = time.perf_counter() + _SLICE_SECONDS
        progress = None
        try:
            while time.perf_counter() < deadline:
                progress = next(self._generator)
        except StopIteration as stop:
            self._on_done(stop.value)
            return
        except Exception as exc:
            self._on_failed(exc)
            return
        if progress is not None:
            self._on_progress(progress)
        if not self._stopped:
            self._after_id = self._widget.after(1, self._tick)
