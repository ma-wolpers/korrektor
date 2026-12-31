"""Progress of a page analysis that runs in small steps (`adapters/gui/sliced_run`)."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass
from typing import TypeVar

_Result = TypeVar("_Result")


@dataclass(frozen=True)
class Progress:
    """``done`` of ``total`` steps; ``phase`` is the German name of what is being done."""

    done: int
    total: int
    phase: str

    def __str__(self) -> str:
        """``Seiten lesen … 40 %``."""
        return f"{self.phase} … {round(100 * self.done / max(self.total, 1))} %"


class WorkMeter:
    """Even progress over phases that differ in length: every phase gets its share of what is left when it begins.

    So a later phase may turn out longer or shorter than expected without the
    display running backwards or jumping at once.
    """

    _FINE = 1000
    """Steps of the whole run, finer than a per cent."""

    def __init__(self) -> None:
        self._reached = self._start = self._end = 0.0
        self._phase = ""

    def begin(self, phase: str, cost: float, later: float) -> None:
        """A phase of ``cost`` begins; ``later`` is what all phases behind it will cost, as far as known now (same unit)."""
        self._phase, self._start = phase, self._reached
        self._end = self._start + (1.0 - self._start) * (cost / (cost + later) if cost + later > 0 else 0.0)

    def at(self, share: float) -> Progress:
        """Progress when ``share`` (0..1) of the current phase is done; never less than what was shown before."""
        self._reached = max(self._reached, self._start + (self._end - self._start) * min(max(share, 0.0), 1.0))
        return Progress(max(1, round(self._reached * self._FINE)), self._FINE, self._phase)

    def follow(self, steps: Generator[float, None, _Result]) -> Generator[Progress, None, _Result]:
        """Run ``steps``, which yields its own share done (0..1), as the current phase; returns its result."""
        while True:
            try:
                share = next(steps)
            except StopIteration as stop:
                self.at(1.0)
                return stop.value
            yield self.at(share)
