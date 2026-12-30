"""The exam file behind an exam: where it was read from, when, its grading catalog and its printed layout (pure).

`CatalogLink` is stored in the exam file under ``catalog_link`` (schema 8)::

    {"source", "read_at", "catalog", "layout"?, "solution_layout"?}

* ``catalog``: the raw grading catalog exactly as the source delivered it
  (`grading_catalog`, the Korrektor's own contract ``korrektor.grading-catalog`` v1).
  Comparing two catalogs answers "has anything changed for the grading?".
* ``layout``/``solution_layout``: where the tasks stand on the printed exam and on the
  printed solution (`print_layout`, measured by the source at export), each with the
  name of its copy in the exam folder. Missing in exams linked before Stufe 2.7 and
  whenever the source had none to give. Kept **beside** the catalog: expectations are
  never printed, so editing them leaves the layout valid (`with_catalog`), and the
  catalog comparison stays free of geometry.

``template_sources`` is not stored and not part of the link's identity (``compare=False``):
right after reading, the absolute paths of the printed PDFs to copy, by the copy's
name (`print_layout.template_name`). Saving the exam copies them and drops the field
(`infrastructure/repositories/template_copies`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from korrektor.core.domain.grading_catalog import GradingCatalog, catalog_from_dict
from korrektor.core.domain.print_layout import PrintLayout, stored_layout


@dataclass(slots=True)
class CatalogLink:
    """The exam file (`.kbw`) behind an exam, with catalog and layout (see the module docstring).

    Attributes:
        source: The exam file's absolute path as chosen.
        read_at: ISO time stamp of the reading.
        catalog_data: The raw catalog; it is parsed on first use (`catalog`).
        layout: Layout of the printed exam, ``None`` if the source gave none.
        solution_layout: Layout of the printed solution, ``None`` if the source gave none.
        template_sources: Pending copies (not stored, not compared).
    """

    source: str
    read_at: str
    catalog_data: dict[str, Any]
    layout: PrintLayout | None = None
    solution_layout: PrintLayout | None = None
    template_sources: Mapping[str, str] = field(default_factory=dict, compare=False)
    _catalog: GradingCatalog | None = field(default=None, repr=False, compare=False)

    @property
    def catalog(self) -> GradingCatalog:
        """The parsed catalog (`catalog_from_dict`, raises `CatalogError` for unusable data)."""
        if self._catalog is None:
            self._catalog = catalog_from_dict(self.catalog_data)
        return self._catalog

    def reads_the_same_as(self, other: CatalogLink | None) -> bool:
        """Whether ``other`` says the same: same file, catalog and layouts (the time of reading does not count)."""
        return (
            other is not None
            and (self.source, self.catalog_data, self.layout, self.solution_layout)
            == (other.source, other.catalog_data, other.layout, other.solution_layout)
        )

    def with_catalog(self, catalog_data: dict[str, Any], read_at: str) -> CatalogLink:
        """This link with a new catalog of the same file, read at ``read_at``; the layouts stay (expectation edits)."""
        return CatalogLink(self.source, read_at, catalog_data, self.layout, self.solution_layout)

    def without_template_sources(self) -> CatalogLink:
        """This link after its copies were made (equal to it, nothing pending)."""
        return replace(self, template_sources={})

    def without_layout(self) -> CatalogLink:
        """This link without the layout of the printed exam (its pages no longer exist, e.g. without persons).

        The solution layout stays: it describes the solution PDF, not the submissions.
        """
        return replace(self, layout=None, template_sources={})

    def to_dict(self) -> dict[str, Any]:
        """The stored form (module docstring); a missing layout is left out."""
        stored: dict[str, Any] = {"source": self.source, "read_at": self.read_at, "catalog": self.catalog_data}
        if self.layout is not None:
            stored["layout"] = self.layout.to_dict()
        if self.solution_layout is not None:
            stored["solution_layout"] = self.solution_layout.to_dict()
        return stored

    @classmethod
    def from_dict(cls, raw: Any) -> CatalogLink | None:
        """The stored link, or ``None`` for a missing/foreign value (the exam then simply has no `.kbw`)."""
        if not isinstance(raw, dict) or not isinstance(raw.get("catalog"), dict):
            return None
        return cls(
            str(raw.get("source", "")).strip(),
            str(raw.get("read_at", "")).strip(),
            raw["catalog"],
            stored_layout(raw.get("layout")),
            stored_layout(raw.get("solution_layout")),
        )
