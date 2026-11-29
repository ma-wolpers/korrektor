"""Turn inserted values (Punkte/Prozent/Note) into Seitenmarken on load (raw dict, idempotent).

Before Korrektur-Schritt 2 ("Ergebnisse eintragen") existed, a Superposition
value was placed from inside a region: it carried that region's ``region_id``
(and so lived and died with the region), and "Alle PDFs überschreiben" burnt
it in only while it lay inside that region's box on the region's page - a
grade placed on another page or beside the region never reached the PDF.

Values now live in Schritt 2 only, as Seitenmarken (``page_level``, see
`PdfAnnotation`). This step converts every mark with a ``live_value`` once:
``page_level`` becomes true, ``region_id`` and ``task_code`` are cleared.
Position, page, style and sync group stay, so the value stays exactly where
it was - it is just bound to the page now. No schema bump: ``page_level`` is
optional, a file is rewritten with it on the next save. Running it again
changes nothing.
"""

from __future__ import annotations

from typing import Any


def detach_live_marks(raw: dict[str, Any]) -> dict[str, Any]:
    """Make every mark with a ``live_value`` a Seitenmarke in ``raw["pdf_annotations"]`` (in place); return ``raw``."""
    marks = raw.get("pdf_annotations")
    if not isinstance(marks, list):
        return raw
    for mark in marks:
        if isinstance(mark, dict) and isinstance(mark.get("live_value"), dict):
            mark["page_level"] = True
            mark["region_id"] = ""
            mark["task_code"] = ""
    return raw
