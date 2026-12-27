"""Progress of a page analysis that runs in small steps (`adapters/gui/sliced_run`)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Progress:
    """``done`` of ``total`` steps; ``phase`` is the German name of what is being done."""

    done: int
    total: int
    phase: str

    def __str__(self) -> str:
        """``Seiten lesen … 40 %``."""
        return f"{self.phase} … {round(100 * self.done / max(self.total, 1))} %"
