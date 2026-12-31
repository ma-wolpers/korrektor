"""How long the steps of the Auto-Justierung take, so that its percentage runs evenly.

The steps differ by a factor of ten and more: comparing two pages for a second copy
takes as long as reading ten. How much there is to do shows only on the way (how
many Grundseiten, how many second copies). So every step gets its share of
what is *left* when it begins (`analysis_progress.WorkMeter`), from the costs measured
here and what is known by then; an estimate for a later step is replaced once its turn comes.

The costs are milliseconds on one laptop (2027-01-01, synthetic A4 pages). Only their ratio counts.
"""

from __future__ import annotations

from dataclasses import dataclass

READ = 100
"""Read, straighten and measure a page."""
COMPARE = 15
CONFIRM = 45
"""Per page and Grundseite: similarity; with a template also the proof of its print."""
DIRECTION = 60
"""Turn a page without Grundseite by its writing."""
COPY = 800
UNLIKE = 100
"""Compare two pages for a second copy: alike, or dismissed at first sight (as most extra sheets are)."""
FIT, FINE_FIT, SHIFT = 1000, 350, 75
"""Lay a page onto its Grundseite: with the printer's scale, with the scanner's only, shift only."""
GUARD = 75
"""Check that no writing leaves the page."""


@dataclass(frozen=True)
class Effort:
    """Costs of the steps for one run. ``slots`` = Grundseiten, before they are known the pages of the longest scan."""

    pages: int
    new: int
    slots: int
    with_template: bool
    only_new: bool

    @property
    def discover(self) -> float:
        """Finding the Grundseiten among the submissions; the pages left to compare halve on average."""
        return 0 if self.with_template else self.slots * (self.pages * COMPARE + 5 * SHIFT)

    @property
    def match(self) -> float:
        """Comparing every page with every Grundseite."""
        return self.pages * self.slots * (COMPARE + (CONFIRM if self.with_template else 0))

    @property
    def _twice(self) -> int:
        """Pages that are probably there a second time: after a Nachscan of the whole exam all old ones."""
        return min(self.new, self.pages - self.new)

    @property
    def copies(self) -> float:
        """Finding the second copies, before the pairs are known."""
        return self._twice * COPY

    @property
    def moving(self) -> int:
        """Pages to lay onto their Grundseite, roughly."""
        return (self.new if self.only_new else self.pages) - self._twice

    @property
    def place(self) -> float:
        """Laying the pages onto each other."""
        return self.moving * (FIT if self.with_template else 2 * SHIFT)

    @property
    def finish(self) -> float:
        """The last look at every page that moves."""
        return self.moving * GUARD
