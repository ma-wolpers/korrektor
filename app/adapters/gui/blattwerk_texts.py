"""Texts of the Blattwerk addon (one place, German with umlauts)."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal

from app.core.domain.blattwerk_sync import CatalogChanges
from app.core.domain.catalog_tasks import CatalogDeviation

RELOAD_TITLE = "Aus Blattwerk neu einlesen"
LINK_TITLE = "Blattwerk-Klausur hinterlegen"
NO_LINK_TEXT = "Für diese Klausur ist keine Blattwerk-Klausur hinterlegt (Klausur → Klausurdaten bearbeiten…)."
UNCHANGED_TEXT = "Die Blattwerk-Klausur ist unverändert."
_LIST_LIMIT = 8


def points_text(value: float | Decimal) -> str:
    """Points as the sheet writes them: decimal comma, real minus sign ("0,5", "−0,5", "2")."""
    return f"{float(value):g}".replace(".", ",").replace("-", "−")


def _listing(lines: list[str]) -> str:
    shown = lines[:_LIST_LIMIT]
    more = [f"… und {len(lines) - _LIST_LIMIT} weitere"] if len(lines) > _LIST_LIMIT else []
    return "\n".join(f"• {line}" for line in [*shown, *more])


def catalog_changes_text(changes: CatalogChanges, display_names: Mapping[str, str]) -> str:
    """What a new catalog changes or affects, grouped; ``display_names`` maps student_id -> name."""
    parts = []
    if changes.changed:
        lines = []
        for change in changes.changed:
            line = f"{change.code}: {points_text(change.old_points)} → {points_text(change.new_points)} P"
            if change.old_bonus != change.new_bonus:
                line += ", jetzt Bonusaufgabe" if change.new_bonus else ", keine Bonusaufgabe mehr"
            lines.append(line)
        parts.append("In Blattwerk andere Punkte als in dieser Klausur:\n" + _listing(lines))
    if changes.over_max:
        lines = [f"{display_names.get(student, student)}, {code}: {points_text(points)} von jetzt {points_text(maximum)} P" for student, code, points, maximum in changes.over_max]
        parts.append("Bewertungen über dem neuen Höchstwert (bitte nachkorrigieren, sie bleiben stehen):\n" + _listing(lines))
    if changes.retick:
        parts.append(
            "Geänderte Erwartungen, die Häkchen dort entfallen (die Punkte bleiben): " + ", ".join(changes.retick)
        )
    if changes.missing:
        parts.append("Nicht in der Blattwerk-Klausur (bleiben normale Aufgaben): " + ", ".join(changes.missing))
    return "\n\n".join(parts)


def deviations_text(deviations: list[CatalogDeviation]) -> str:
    """One line naming explicit points that differ from the `.kbw` (``""`` if none): "Anders als in Blattwerk: 2A 3 P (kbw 2 P)".

    Shown below the Zuschnitt checklist while typing and in the status line
    after saving; the deviating value is allowed and kept (user decision).
    """
    if not deviations:
        return ""
    parts = []
    for item in deviations:
        own = f"{points_text(item.points)} P{' Bonus' if item.bonus else ''}"
        kbw = f"{points_text(float(item.catalog_points))} P{' Bonus' if item.catalog_bonus else ''}"
        parts.append(f"{item.code} {own} (kbw {kbw})")
    return "Anders als in Blattwerk: " + ", ".join(parts)


def unlink_text(tick_count: int) -> str:
    return (
        f"Ohne Blattwerk-Klausur entfallen die Häkchen von {tick_count} Bewertung(en) der Abhakeliste. "
        "Die Punkte bleiben. Trotzdem entfernen?"
    )
