"""Editing expectations in the exam file of a catalog source: the values both sides agree on (pure).

The expectations live in the exam file (today a Blattwerk `.kbw`); only the source
reads and changes its text. The Korrektor asks it through the port
`core/ports/catalog_source.CatalogSource` and works with these values:

* `EditView`: the editing view of one version of the file - raw text and values of
  every expectation (`RawExpectation`, notation as in the source), the kinds to choose
  from, the catalog of that version and a ``digest`` naming it.
* `TargetEdit`: the complete wanted list of every changed target. Kept entries stay in
  their order, new ones follow; the position in that list is the expectation's new
  catalog index (`known_pairs`).
* `EditedKbw`: the new file text with its catalog and warnings; a refusal is
  `EditRefused` with the source's reason.

How these travel (JSON, a function call) is the source adapter's business - today
Schulpilot's bridge Blattwerk → Korrektor, the one translator of that pair.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from korrektor.core.domain.grading_catalog import Expectation


@dataclass(frozen=True, slots=True)
class RawExpectation:
    """One expectation as the exam file holds it: raw ``text`` in the source's notation and the values of its bracket."""

    text: str
    points: Decimal | None = None
    path: str | None = None
    cap: Decimal | None = None
    kind: str | None = None

    def as_expectation(self, index: int) -> Expectation:
        """The same expectation for the scoring rules (`role_of`, `raw_total`); the text stays raw."""
        deduction = self.points is not None and self.points < 0
        return Expectation(index, self.text, (), self.points, self.path, self.cap, deduction, kind=self.kind)


@dataclass(frozen=True, slots=True)
class KindChoice:
    """One expectation kind of the source's catalogue; ``deduction_only``: only useful for a deduction."""

    key: str
    label: str
    symbol: str
    deduction_only: bool


@dataclass(frozen=True, slots=True)
class EditView:
    """The editing view of one version of an exam file.

    ``digest``: SHA-256 (hex) of the file's bytes this view was made from; the Korrektor
    compares it with the bytes it read itself, so a view always belongs to exactly those
    bytes. ``catalog_data``: that version's catalog (`grading_catalog`, raw).
    ``targets``: ``(code, notes)`` -> its expectations; ``notes`` is the task level of a
    task with subtasks, whose ``code`` is the task number. An exam with blocking errors
    has no targets; the reasons are in ``catalog_data["errors"]``.
    ``backup``: the source's setting "Backup beim Speichern" is on.
    """

    digest: str
    catalog_data: dict[str, Any]
    kinds: tuple[KindChoice, ...]
    targets: dict[tuple[str, bool], tuple[RawExpectation, ...]]
    backup: bool


@dataclass(frozen=True, slots=True)
class EditItem:
    """One wanted expectation; ``index`` is its current position, ``None`` = new."""

    index: int | None
    raw: RawExpectation


@dataclass(frozen=True, slots=True)
class TargetEdit:
    """The complete wanted list of one target (see `EditView.targets` for ``code`` and ``notes``)."""

    code: str
    notes: bool
    items: tuple[EditItem, ...]


@dataclass(frozen=True, slots=True)
class EditedKbw:
    """The new file text, its catalog (raw) and the warnings that only exist since the edit.

    ``text`` is the exact new content, to be written as UTF-8 without touching line endings.
    """

    text: str
    catalog_data: dict[str, Any]
    warnings: tuple[str, ...]


class EditRefused(ValueError):
    """The source refused an edit; German message. ``target``/``position`` name the expectation if known."""

    def __init__(self, message: str, target: tuple[str, bool] | None = None, position: int | None = None) -> None:
        super().__init__(message)
        self.target, self.position = target, position


def known_pairs(edits: Sequence[TargetEdit]) -> dict[str, dict[int, int]]:
    """Code -> old index -> new index for every edited task (task-level notes are never ticked)."""
    return {
        edit.code: {item.index: position for position, item in enumerate(edit.items) if item.index is not None}
        for edit in edits
        if not edit.notes
    }
