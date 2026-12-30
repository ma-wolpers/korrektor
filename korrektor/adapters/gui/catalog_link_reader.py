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
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.files import query

from korrektor.core.domain.grading_catalog import CatalogError, CatalogLink, catalog_from_dict
from korrektor.core.domain.models import utc_now_iso
from korrektor.core.ports.catalog_source import CatalogSource, CatalogSourceError

KBW_SUFFIX = ".kbw"
WRONG_TYPE_TEXT = "Bitte eine Blattwerk-Klausur (.kbw) wählen."
MISSING_TEXT = "Diese Datei gibt es nicht (mehr)."
NO_SOURCE_TEXT = "Eine Blattwerk-Klausur lässt sich nur im Schulpiloten hinterlegen."


def read_link(path: str, source: CatalogSource) -> CatalogLink:
    """Read ``path`` through ``source`` and check the catalog.

    Raises:
        CatalogSourceError, CatalogError: with a German message.
    """
    data = source.read_catalog(path)
    catalog_from_dict(data)
    return CatalogLink(path, utc_now_iso(), data)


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
