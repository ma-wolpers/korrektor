"""A catalog source for the tests: the port `CatalogSource` without Blattwerk, synthetic exam only.

The "`.kbw`" is a JSON file ``{"catalog", "targets"}``, so the tests see real
bytes on disk change. ``layouts`` (by version, `print_layout` format with
``template_pdf``) is what every reading reports about the printed PDFs; default none.
`open_source` only records the path. Text is taken over as `plain`; sums are not checked
(that is Blattwerk's job, see the contract tests of Schulpilot's bridge).
Hand it in with `with_source` (``deps.catalog_source``).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from korrektor.core.domain.catalog_edit import EditedKbw, EditRefused, EditView, KindChoice, RawExpectation, TargetEdit
from korrektor.core.domain.grading_catalog import decimal_or_none
from korrektor.core.ports.catalog_source import CatalogRead, CatalogSourceError
from tests.catalog_fixtures import catalog_data

_VALUES = ("points", "path", "cap", "kind")


def kbw_bytes(raw_catalog: dict | None = None) -> bytes:
    """Content of the stand-in `.kbw` for ``raw_catalog`` (default: the synthetic exam)."""
    raw = raw_catalog or catalog_data()
    targets = [
        {"code": task["code"], "notes": False, "entries": [{"text": e["plain"], **{key: e[key] for key in _VALUES}} for e in task["expectations"]]}
        for task in raw["tasks"]
    ]
    targets.insert(0, {"code": "1", "notes": True, "entries": []})
    return json.dumps({"catalog": raw, "targets": targets}, ensure_ascii=False).encode("utf-8")


def with_source(controller, source: FakeCatalogSource) -> FakeCatalogSource:
    """Plug ``source`` into ``controller`` as its ``deps.catalog_source`` and return it."""
    controller._deps = replace(controller._deps, catalog_source=source)
    return source


class FakeCatalogSource:
    """Implements `CatalogSource` on stand-in files; records reads, requests and backups.

    ``catalog_for``: if set, `read_catalog` answers with it instead of reading the file
    (for files whose content does not matter). ``refusal``: `edit_expectations` raises it.
    """

    def __init__(self, catalog_for: Callable[[str], dict] | None = None) -> None:
        self.catalog_for = catalog_for
        self.reads: list[str] = []
        self.requests: list[tuple[EditView, list[TargetEdit]]] = []
        self.backups: list[str] = []
        self.backup_on = False
        self.backup_fails = False
        self.refusal: EditRefused | None = None
        self.warnings: list[str] = []
        self.layouts: dict[str, dict] = {}
        self.opened: list[str] = []

    @staticmethod
    def _load(path) -> dict:
        return json.loads(Path(path).read_bytes())

    def read_catalog(self, path: str) -> CatalogRead:
        self.reads.append(path)
        catalog = self.catalog_for(path) if self.catalog_for is not None else self._load(path)["catalog"]
        return CatalogRead(catalog, {variant: dict(raw) for variant, raw in self.layouts.items()})

    def open_source(self, path: str) -> None:
        self.opened.append(path)

    def read_expectations(self, path: str) -> EditView:
        content = self._load(path)
        targets = {
            (target["code"], target["notes"]): tuple(
                RawExpectation(entry["text"], decimal_or_none(entry["points"]), entry["path"], decimal_or_none(entry["cap"]), entry["kind"])
                for entry in target["entries"]
            )
            for target in content["targets"]
        }
        kinds = (KindChoice("formales", "Formales", "✍", False),)
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        return EditView(digest, content["catalog"], kinds, targets, self.backup_on)

    def edit_expectations(self, path: str, view: EditView, edits: Sequence[TargetEdit]) -> EditedKbw:
        self.requests.append((view, list(edits)))
        if self.refusal is not None:
            raise self.refusal
        raw = self._load(path)["catalog"]
        for edit in edits:
            if edit.notes:
                continue
            task = next(task for task in raw["tasks"] if task["code"] == edit.code)
            task["expectations"] = [
                {"index": position, "label": None, "plain": item.raw.text, "runs": [{"kind": "text", "text": item.raw.text, "bold": False, "italic": False}],
                 "deduction": item.raw.points is not None and item.raw.points < 0, "kind_symbol": None, "kind_label": None,
                 "points": _text(item.raw.points), "path": item.raw.path, "cap": _text(item.raw.cap), "kind": item.raw.kind}
                for position, item in enumerate(edit.items)
            ]
        return EditedKbw(kbw_bytes(raw).decode("utf-8"), raw, tuple(self.warnings))

    def backup(self, path: str) -> str | None:
        if self.backup_fails:
            raise CatalogSourceError("kein Platz")
        self.backups.append(Path(path).read_text(encoding="utf-8"))
        return "sicherung.kbw"


def _text(value: Decimal | None) -> str | None:
    """Exact decimal string, like a source writes numbers into the catalog."""
    return None if value is None else f"{value:f}"
