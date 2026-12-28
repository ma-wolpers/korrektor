"""Contract for editing expectations through Blattwerk: what it sends, what it is asked (pure).

Counterpart of Blattwerk's `blattwerk/cli/exam_expectations_cli.py`. Only
Blattwerk reads and writes `.kbw` text; this module turns its JSON into
values and an edit into its request:

* `view_from_answer`: the editing view of a file - raw text and values of
  every expectation (`RawExpectation`, notation as in Blattwerk), the kinds to
  choose from, the current manifest and a ``digest`` naming this version.
* `edit_request`: the complete wanted list of every changed target. Kept
  entries stay in their order, new ones follow; the position in that list is
  the expectation's new manifest index (`known_pairs`).
* `edited_from_answer`: the new file text with its manifest and warnings, or
  `EditRefused` with Blattwerk's reason.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from korrektor.core.domain.blattwerk_catalog import CatalogError, Expectation, decimal_or_none

EDIT_SCHEMA = "blattwerk.exam-expectations"
SUPPORTED_EDIT_VERSION = 1


@dataclass(frozen=True, slots=True)
class RawExpectation:
    """One expectation as the `.kbw` holds it: raw ``text`` in Blattwerk's notation and the values of its bracket."""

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
    """One expectation kind of Blattwerk's catalogue; ``deduction_only``: only useful for a deduction."""

    key: str
    label: str
    symbol: str
    deduction_only: bool


@dataclass(frozen=True, slots=True)
class EditView:
    """The editing view of one version of a `.kbw`.

    ``targets``: ``(code, notes)`` -> its expectations; ``notes`` is the task
    level of a task with subtasks, whose ``code`` is the task number.
    ``backup``: Blattwerk's setting "Backup beim Speichern" is on.
    """

    digest: str
    manifest: dict[str, Any]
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
    """The new file text, its manifest and the warnings that only exist since the edit."""

    text: str
    manifest: dict[str, Any]
    warnings: tuple[str, ...]


class EditRefused(ValueError):
    """Blattwerk refused an edit; German message. ``target``/``position`` name the expectation if known."""

    def __init__(self, message: str, target: tuple[str, bool] | None = None, position: int | None = None) -> None:
        super().__init__(message)
        self.target, self.position = target, position


def view_from_answer(answer: Any) -> EditView:
    """Check Blattwerk's answer and build the editing view.

    Raises:
        CatalogError: no such answer, another version, or an error (its message).
            Blocking errors *of the exam* stay in ``manifest["errors"]`` for `catalog_from_manifest`.
    """
    for error in _checked(answer).get("errors") or []:
        raise CatalogError(str(error.get("message") or "Blattwerk konnte die Klausur nicht lesen."))
    targets = {
        (str(raw["code"]), bool(raw.get("notes"))): tuple(
            RawExpectation(str(entry["text"]), decimal_or_none(entry.get("points")), entry.get("path"), decimal_or_none(entry.get("cap")), entry.get("kind"))
            for entry in raw["entries"]
        )
        for raw in answer["targets"]
    }
    kinds = tuple(KindChoice(raw["key"], raw["label"], raw.get("symbol") or "", bool(raw.get("deduction_only"))) for raw in answer["kinds"])
    return EditView(str(answer["digest"]), answer["manifest"], kinds, targets, bool(answer.get("backup")))


def edit_request(view: EditView, edits: Iterable[TargetEdit]) -> dict[str, Any]:
    """The request JSON for ``edits`` of the version ``view`` was read from (numbers as exact decimal strings)."""
    return {"digest": view.digest, "edits": [
        {"code": edit.code, "notes": edit.notes, "items": [
            {"index": item.index, "text": item.raw.text, "points": _number(item.raw.points), "path": item.raw.path,
             "cap": _number(item.raw.cap), "kind": item.raw.kind}
            for item in edit.items
        ]}
        for edit in edits
    ]}


def edited_from_answer(answer: Any) -> EditedKbw:
    """The edited file from Blattwerk's answer.

    Raises:
        EditRefused: Blattwerk named a reason.
        CatalogError: no such answer or another version.
    """
    for error in _checked(answer).get("errors") or []:
        target = error.get("target")
        named = (str(target["code"]), bool(target.get("notes"))) if isinstance(target, dict) else None
        raise EditRefused(str(error.get("message") or "Blattwerk hat die Änderung abgelehnt."), named, error.get("position"))
    return EditedKbw(answer["text"], answer["manifest"], tuple(answer.get("warnings") or ()))


def known_pairs(edits: Sequence[TargetEdit]) -> dict[str, dict[int, int]]:
    """Code -> old index -> new index for every edited task (task-level notes are never ticked)."""
    return {
        edit.code: {item.index: position for position, item in enumerate(edit.items) if item.index is not None}
        for edit in edits
        if not edit.notes
    }


def _checked(answer: Any) -> dict[str, Any]:
    """``answer`` if it has this contract's schema and version, else `CatalogError`."""
    if not isinstance(answer, dict) or answer.get("schema") != EDIT_SCHEMA:
        raise CatalogError("Die Antwort von Blattwerk ist nicht lesbar.")
    if answer.get("version") != SUPPORTED_EDIT_VERSION:
        raise CatalogError(
            f"Blattwerk bearbeitet Erwartungen in Version {answer.get('version')!r}, dieser Korrektor versteht Version "
            f"{SUPPORTED_EDIT_VERSION}. Bitte Korrektor und Blattwerk auf denselben Stand bringen."
        )
    return answer


def _number(value: Decimal | None) -> str | None:
    """Exact decimal string or ``None``."""
    return None if value is None else f"{value:f}"
