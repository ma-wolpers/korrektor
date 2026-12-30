"""Where the tasks stand on the printed exam: the layout its source measured when it was exported (pure).

A catalog source (today Blattwerk, through Schulpilot's bridge) measures the exported
exam PDF and hands the result over with the catalog (`CatalogRead`). The Korrektor
keeps it beside the catalog in `grading_catalog.CatalogLink`, never inside it: the
catalog decides "has anything changed for the grading?", the layout only where things
are on the page (an expectation edit leaves the layout as it is, because expectations
are never printed).

Format (the Korrektor's own; the bridge translates into it)::

    {"status": "ok" | "missing" | "outdated", "message": str,
     "pages": [{"width", "height"}],
     "regions": [{"code", "page", "box": [x0, y0, x1, y1]}],
     "answer_fields": [{...}],
     "template": ".korrektor_vorlage/<hash>/vorlage.pdf" | null}

Pages count from 1; sizes and boxes are PDF points with the origin top left, the same
convention as `model_regions.RegionBox`. ``answer_fields`` stay raw here (one entry per
check box, read by the check-box reading of Stufe 2.12). ``status`` other than ``ok``
means: no geometry (empty lists, no template) and ``message`` says what to do (German,
from the source, e.g. "Bitte in Blattwerk neu exportieren").

``template`` is the copy of the printed PDF inside the exam folder, relative to it
(`template_name`): ``<TEMPLATE_DIR_NAME>/<first 16 hex digits of its SHA-256>/<file>``.
Naming the copy by its content makes copying idempotent (the same PDF is the same
name, re-reading an unchanged exam changes nothing) and keeps every older copy in
place, so undo and redo only switch the name stored in the exam file. Coming from the
source, the absolute path to copy from travels beside the link (`CatalogLink.template_sources`),
never in this format.

GRENZE(vorlagen-kopien): older copies are never deleted while the exam lives (they are
what undo goes back to); deleting the exam deletes them (`exam_erasure`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from korrektor.core.domain.model_regions import RegionBox

_LOG = logging.getLogger(__name__)

STATUS_OK = "ok"
STATUS_MISSING = "missing"
STATUS_OUTDATED = "outdated"
STATUSES = (STATUS_OK, STATUS_MISSING, STATUS_OUTDATED)

VARIANT_TASK = "task"
VARIANT_SOLUTION = "solution"
_FILE_OF_VARIANT = {VARIANT_TASK: "vorlage.pdf", VARIANT_SOLUTION: "loesung.pdf"}

TEMPLATE_DIR_NAME = ".korrektor_vorlage"
"""Folder of the template copies inside an exam folder; the submission scan never looks into sub-folders."""
_HASH_DIGITS = 16


class LayoutError(ValueError):
    """Layout data of a source that the Korrektor cannot use (German message)."""


@dataclass(frozen=True, slots=True)
class LayoutRegion:
    """Where one (sub)task stands: its catalog code, the page (from 1) and the box on it."""

    code: str
    page: int
    box: RegionBox


@dataclass(frozen=True, slots=True)
class PrintLayout:
    """The measured layout of one printed version (task sheet or solution), see the module docstring.

    Attributes:
        status: ``ok``, ``missing`` or ``outdated``.
        message: What to do when the status is not ``ok`` (empty otherwise).
        pages: ``(width, height)`` of every page in points.
        regions: Every (sub)task region, in print order.
        answer_fields: Raw check-box entries (Stufe 2.12).
        template: Relative name of the template copy in the exam folder, ``None`` without one.
    """

    status: str
    message: str = ""
    pages: tuple[tuple[float, float], ...] = ()
    regions: tuple[LayoutRegion, ...] = ()
    answer_fields: tuple[dict[str, Any], ...] = ()
    template: str | None = None

    @property
    def is_usable(self) -> bool:
        """True when regions can be placed: status ``ok`` and a template copy to align onto."""
        return self.status == STATUS_OK and self.template is not None

    def regions_of(self, code: str) -> tuple[LayoutRegion, ...]:
        """Every region of the (sub)task ``code``, in print order (two over a page break); ``()`` for an unknown code.

        Codes are the catalog's (`points_model.iter_units` in the source), the same the
        exam's tasks carry once the Zuschnitt made them, so the match is exact.
        """
        return tuple(region for region in self.regions if region.code == code)

    def to_dict(self) -> dict[str, Any]:
        """The stored form (module docstring)."""
        return {
            "status": self.status,
            "message": self.message,
            "pages": [{"width": width, "height": height} for width, height in self.pages],
            "regions": [{"code": r.code, "page": r.page, "box": [r.box.x0, r.box.y0, r.box.x1, r.box.y1]} for r in self.regions],
            "answer_fields": [dict(item) for item in self.answer_fields],
            "template": self.template,
        }


def layout_from_dict(raw: Any, *, template: str | None) -> PrintLayout:
    """Parse layout data (module docstring); ``template`` is set by the caller (stored name or a new copy's name).

    A layout without status ``ok`` keeps only its status and message, whatever else it
    carries, so a stale geometry can never be used.

    Raises:
        LayoutError: Not a layout, an unknown status, or broken geometry.
    """
    if not isinstance(raw, dict):
        raise LayoutError("Die Lage der Aufgaben fehlt oder ist kein Datensatz.")
    status = raw.get("status")
    if status not in STATUSES:
        raise LayoutError(f"Unbekannter Stand der Lage der Aufgaben: {status!r}.")
    message = str(raw.get("message") or "")
    if status != STATUS_OK:
        return PrintLayout(status, message)
    try:
        pages = tuple((float(page["width"]), float(page["height"])) for page in raw.get("pages") or [])
        regions = tuple(_region(item, len(pages)) for item in raw.get("regions") or [])
        answer_fields = tuple(dict(item) for item in raw.get("answer_fields") or [])
    except (KeyError, TypeError, ValueError) as exc:
        raise LayoutError(f"Die Lage der Aufgaben ist beschädigt ({exc}).") from exc
    return PrintLayout(status, message, pages, regions, answer_fields, template)


def stored_layout(raw: Any) -> PrintLayout | None:
    """The layout as stored in an exam file, ``None`` for none; damaged data is logged and dropped (re-read restores it)."""
    if raw is None:
        return None
    try:
        return layout_from_dict(raw, template=raw.get("template") if isinstance(raw.get("template"), str) else None)
    except LayoutError:
        _LOG.warning("Gespeicherte Lage der Aufgaben unbrauchbar, sie bleibt bis zum Neu-Einlesen aus.", exc_info=True)
        return None


def template_name(content_sha256: str, variant: str) -> str:
    """Relative name of the template copy for a PDF with this content (module docstring)."""
    return f"{TEMPLATE_DIR_NAME}/{content_sha256[:_HASH_DIGITS]}/{_FILE_OF_VARIANT[variant]}"


def _region(raw: dict[str, Any], page_count: int) -> LayoutRegion:
    """One region; its page must exist and its box must have an area."""
    x0, y0, x1, y1 = (float(value) for value in raw["box"])
    page = int(raw["page"])
    if not 1 <= page <= page_count or x1 <= x0 or y1 <= y0:
        raise ValueError(f"Bereich {raw.get('code')!r} liegt nicht auf einer Seite")
    return LayoutRegion(str(raw["code"]), page, RegionBox(x0, y0, x1, y1))
