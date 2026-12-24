"""Read a Blattwerk exam (`.kbw`) chosen in an exam form: check it inline, read it once, hand out the link.

The exam forms (`exam_details_form`) use `BlattwerkLinkReader.problem` as the
field check of "Blattwerk-Klausur", so an unusable file (wrong type, missing,
Blattwerk not found, errors in the exam) is reported directly below the field
and the form stays open with everything typed. A file that passed is kept,
so `link_for` after the form returns the very manifest that was checked -
Blattwerk is not asked twice. The current link of an edited exam is passed in
as ``keep``: an unchanged path is never read again (re-reading is the
explicit action "Aus Blattwerk neu einlesen"). Blattwerk itself is reached
through the `BlattwerkBridge` of the wiring (``deps.blattwerk``).
"""

from __future__ import annotations

from pathlib import Path

from bw_gui.files import query

from korrektor.core.domain.blattwerk_catalog import BlattwerkLink, CatalogError, catalog_from_manifest
from korrektor.core.domain.models import utc_now_iso
from korrektor.infrastructure.blattwerk.blattwerk_bridge import BlattwerkBridge, BlattwerkUnavailable

KBW_SUFFIX = ".kbw"
WRONG_TYPE_TEXT = "Bitte eine Blattwerk-Klausur (.kbw) wählen."
MISSING_TEXT = "Diese Datei gibt es nicht (mehr)."


def read_link(source: str, blattwerk: BlattwerkBridge) -> BlattwerkLink:
    """Read ``source`` through ``blattwerk`` and check the manifest.

    Raises:
        BlattwerkUnavailable, CatalogError: with a German message.
    """
    manifest = blattwerk.read_manifest(source)
    catalog_from_manifest(manifest)
    return BlattwerkLink(source, utc_now_iso(), manifest)


class BlattwerkLinkReader:
    """Field check + cache for one form (see module docstring)."""

    def __init__(self, blattwerk: BlattwerkBridge, keep: BlattwerkLink | None = None) -> None:
        """Start empty, or with ``keep`` (the current link of an edited exam) already known.

        Args:
            blattwerk: The wiring's bridge (``deps.blattwerk``) that reads new files.
            keep: Link whose path counts as checked and is never read again.
        """
        self._blattwerk = blattwerk
        self._links: dict[str, BlattwerkLink] = {}
        if keep is not None:
            self._links[keep.source] = keep

    def problem(self, text: str) -> str | None:
        """German message for an unusable path, ``None`` for an empty or a good one (then it is read and kept)."""
        source = text.strip()
        if not source or source in self._links:
            return None
        if Path(source).suffix.lower() != KBW_SUFFIX:
            return WRONG_TYPE_TEXT
        if not query.is_file(source):
            return MISSING_TEXT
        try:
            self._links[source] = read_link(source, self._blattwerk)
        except (BlattwerkUnavailable, CatalogError) as exc:
            return str(exc)
        return None

    def link_for(self, text: str) -> BlattwerkLink | None:
        """The link read for ``text`` (``None`` for an empty path); only valid after `problem` accepted it."""
        source = text.strip()
        return self._links.get(source) if source else None
