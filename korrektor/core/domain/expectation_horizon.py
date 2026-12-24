"""Expectation horizon of one catalog code: sections and the one numbering (pure, no GUI).

Blattwerk's scoring rule (`expectation_items.expectation_points_total`)
defines four roles of an expectation, and this module is the Korrektor's one
place that reads them:

- **Option** (``cap`` set, e.g. ``1/2P``): counts up to the shared cap ``k``;
  an option wins over a path letter, as in Blattwerk.
- **Path** (``path`` a-e): only the best path counts.
- **Deduction** (negative points, ``−0,5P``): subtracted once when ticked.
- **Shared**: everything else; counts always.

`horizon_sections` orders them shared -> paths (by letter) -> options ->
deductions and numbers every expectation with points 1, 2, 3 … in that
display order. The number is what the user sees and presses (digit keys in
the Abhakeliste); the stored tick is ``Expectation.index``, the manifest's
stable position, so a different display order never changes saved ticks.
Expectations without points (notes) are shown without a number.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from korrektor.core.domain.blattwerk_catalog import Expectation

SHARED = "shared"
PATH = "path"
OPTIONS = "options"
DEDUCTIONS = "deductions"
_ORDER = (SHARED, PATH, OPTIONS, DEDUCTIONS)


@dataclass(frozen=True, slots=True)
class HorizonItem:
    """One expectation with its display number (``None`` = note without points, never tickable)."""

    number: int | None
    expectation: Expectation


@dataclass(frozen=True, slots=True)
class HorizonSection:
    """Expectations of one role; ``path`` for a path section, ``cap`` (largest given) for the options."""

    role: str
    items: tuple[HorizonItem, ...]
    path: str | None = None
    cap: Decimal | None = None


def role_of(expectation: Expectation) -> str:
    """`SHARED`, `PATH`, `OPTIONS` or `DEDUCTIONS` (Blattwerk's precedence: deduction, then option, then path)."""
    points = expectation.points
    if expectation.deduction or (points is not None and points < 0):
        return DEDUCTIONS
    if expectation.cap is not None:
        return OPTIONS
    if expectation.path is not None:
        return PATH
    return SHARED


def horizon_sections(expectations: Iterable[Expectation]) -> list[HorizonSection]:
    """Group ``expectations`` into display sections and number those with points (see module docs).

    Within a section the manifest order is kept; empty sections are left
    out. Several caps among the options (Blattwerk reports that as an
    error) count with the largest, as in Blattwerk.
    """
    buckets: dict[tuple[str, str | None], list[Expectation]] = {}
    for expectation in expectations:
        role = role_of(expectation)
        buckets.setdefault((role, expectation.path if role == PATH else None), []).append(expectation)
    keys = sorted(buckets, key=lambda key: (_ORDER.index(key[0]), key[1] or ""))
    sections: list[HorizonSection] = []
    number = 0
    for role, path in keys:
        items = []
        for expectation in buckets[(role, path)]:
            if expectation.points is None:
                items.append(HorizonItem(None, expectation))
            else:
                number += 1
                items.append(HorizonItem(number, expectation))
        caps = [item.cap for item in buckets[(role, path)] if item.cap is not None]
        sections.append(HorizonSection(role, tuple(items), path, max(caps) if caps else None))
    return sections


def numbered(expectations: Iterable[Expectation]) -> dict[int, Expectation]:
    """Display number -> expectation for every tickable expectation (the digit keys' map)."""
    return {item.number: item.expectation for section in horizon_sections(expectations) for item in section.items if item.number is not None}
