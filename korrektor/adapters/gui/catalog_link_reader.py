"""Read a Blattwerk exam (`.kbw`) chosen in an exam form: check it inline, read it once, hand out the link.

The exam forms (`exam_details_form`) use `CatalogLinkReader.problem` as the
field check of "Blattwerk-Klausur", so an unusable file (wrong type, missing,
the source failing, errors in the exam) is reported directly below the field
and the form stays open with everything typed. A file that passed is kept,
so `link_for` after the form returns the very catalog that was checked -
the source is not asked twice. The current link of an edited exam is passed in
as ``keep``: an unchanged path is never read again (re-reading is the
explicit action "Aus Blattwerk neu einlesen").

The source is the wiring's `CatalogSource` (``deps.catalog_source``). Without one
(Korrektor started on its own) the form has no field at all (`can_link`); the kept
link of an edited exam stays as it is.

`read_link` is the one place a link is made from a source: it takes the layouts of
the printed versions along (`print_layout`) and names their copies by content
(`print_layout.template_name`); the copies themselves are made when the exam is
saved (`template_copies`). A layout that cannot be used never blocks the points: it
becomes status ``missing`` with the reason (user decision 2026-12-27).
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

from bw_gui.files import FileServiceError, query, read_bytes

from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.grading_catalog import CatalogError, catalog_from_dict
from korrektor.core.domain.models import utc_now_iso
from korrektor.core.domain.print_layout import (
    STATUS_MISSING,
    STATUS_OK,
    VARIANT_SOLUTION,
    VARIANT_TASK,
    LayoutError,
    PrintLayout,
    layout_from_dict,
    template_name,
)
from korrektor.core.ports.catalog_source import CatalogRead, CatalogSource, CatalogSourceError

KBW_SUFFIX = ".kbw"
WRONG_TYPE_TEXT = "Bitte eine Blattwerk-Klausur (.kbw) wählen."
MISSING_TEXT = "Diese Datei gibt es nicht (mehr)."
NO_SOURCE_TEXT = "Eine Blattwerk-Klausur lässt sich nur im Schulpiloten hinterlegen."


def read_link(path: str, source: CatalogSource) -> CatalogLink:
    """Read ``path`` through ``source`` and check the catalog.

    Raises:
        CatalogSourceError, CatalogError: with a German message.
    """
    read = source.read_catalog(path)
    catalog_from_dict(read.catalog)
    sources: dict[str, str] = {}
    layout = _layout(read, VARIANT_TASK, sources)
    solution_layout = _layout(read, VARIANT_SOLUTION, sources)
    return CatalogLink(path, utc_now_iso(), read.catalog, layout, solution_layout, sources)


def _layout(read: CatalogRead, variant: str, sources: dict[str, str]) -> PrintLayout | None:
    """The layout of one printed version, with the name of its copy (added to ``sources``); ``None`` if the source gave none."""
    raw = read.layouts.get(variant)
    if raw is None:
        return None
    try:
        layout = layout_from_dict(raw, template=None)
    except LayoutError as exc:
        return PrintLayout(STATUS_MISSING, str(exc))
    pdf = raw.get("template_pdf")
    if layout.status != STATUS_OK or not pdf:
        return layout
    try:
        digest = hashlib.sha256(read_bytes(Path(pdf))).hexdigest()
    except FileServiceError as exc:
        return PrintLayout(STATUS_MISSING, f"Das gedruckte PDF ist nicht lesbar ({exc}).")
    name = template_name(digest, variant)
    sources[name] = str(pdf)
    return replace(layout, template=name)


class CatalogLinkReader:
    """Field check + cache for one form (see module docstring)."""

    def __init__(self, source: CatalogSource | None, keep: CatalogLink | None = None) -> None:
        """Start empty, or with ``keep`` (the current link of an edited exam) already known.

        Args:
            source: The wiring's source (``deps.catalog_source``) that reads new files;
                ``None`` = no field in the form (`can_link`).
            keep: Link whose path counts as checked and is never read again.
        """
        self._source = source
        self._links: dict[str, CatalogLink] = {}
        if keep is not None:
            self._links[keep.source] = keep

    @property
    def can_link(self) -> bool:
        """Whether the form offers the field: only with a source (Schulpilot)."""
        return self._source is not None

    def problem(self, text: str) -> str | None:
        """German message for an unusable path, ``None`` for an empty or a good one (then it is read and kept)."""
        path = text.strip()
        if not path or path in self._links:
            return None
        if Path(path).suffix.lower() != KBW_SUFFIX:
            return WRONG_TYPE_TEXT
        if not query.is_file(path):
            return MISSING_TEXT
        if self._source is None:  # the field is not offered without a source (`can_link`); nothing is read
            return NO_SOURCE_TEXT
        try:
            self._links[path] = read_link(path, self._source)
        except (CatalogSourceError, CatalogError) as exc:
            return str(exc)
        return None

    def link_for(self, text: str) -> CatalogLink | None:
        """The link read for ``text`` (``None`` for an empty path); only valid after `problem` accepted it (or it was kept)."""
        path = text.strip()
        return self._links.get(path) if path else None
