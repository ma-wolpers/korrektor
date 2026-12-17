"""Texts of the Blattwerk addon (one place, German with umlauts)."""

from __future__ import annotations

from collections.abc import Mapping

from app.core.domain.blattwerk_catalog import Expectation, points_text
from app.core.domain.blattwerk_sync import CatalogChanges
from app.core.domain.catalog_tasks import CatalogDeviation

RELOAD_TITLE = "Aus Blattwerk neu einlesen"
LINK_TITLE = "Blattwerk-Klausur hinterlegen"
NO_LINK_TEXT = "Für diese Klausur ist keine Blattwerk-Klausur hinterlegt (Klausur → Klausurdaten bearbeiten…)."
UNCHANGED_TEXT = "Die Blattwerk-Klausur ist unverändert."
REMAP_INTRO = (
    "Diese abgehakten Erwartungen stehen nicht mehr wortgleich in der Blattwerk-Klausur. "
    "Nur umformuliert: neue Fassung wählen, die Häkchen bleiben. Neu oder ersetzt: die Häkchen entfallen."
)
REMAP_DROP = "neu / ersetzt – Häkchen löschen"
REMAP_TWICE = "Diese Erwartung ist schon einer anderen zugeordnet."
_LIST_LIMIT = 8
_TEXT_LIMIT = 90


def shortened(text: str, limit: int = _TEXT_LIMIT) -> str:
    """``text`` on one line, cut to ``limit`` characters with "…" (expectations in lists and choices)."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def expectation_choice_label(number: int | str, expectation: Expectation) -> str:
    """One expectation in a choice list: display number and shortened text, "3. Schleife erkannt …".

    The one label of an expectation in a list to pick from (mapping dialog,
    Supersymbol "Nach"); ``number`` is the display number of
    `expectation_horizon.numbered` (or "–" when there is none).
    """
    return f"{number}. {shortened(expectation.plain)}"


def reloaded_status(file_name: str, rescored: int) -> str:
    """Status line after "Aus Blattwerk neu einlesen"; names how many scores now follow moved ticks."""
    if not rescored:
        return f"Aus Blattwerk neu eingelesen: {file_name}"
    return f"Aus Blattwerk neu eingelesen: {file_name} – {rescored} Bewertung(en) aus den Häkchen neu berechnet"


def remap_label(text: str, ticked_by: int) -> str:
    """Label of one question in the mapping dialog: the old expectation and how many people ticked it."""
    return f"„{shortened(text, 160)}“\n(bei {ticked_by} {'Person' if ticked_by == 1 else 'Personen'} abgehakt)"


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
    if changes.moved:
        parts.append("Häkchen bleiben, die Erwartungen sind nur umformuliert oder umsortiert: " + ", ".join(changes.moved))
    if changes.lost:
        lines = [
            f"{question.code} „{shortened(question.old.plain, 60)}“ bei {question.ticked_by} {'Person' if question.ticked_by == 1 else 'Personen'}"
            for question in changes.lost
        ]
        parts.append(
            "Häkchen entfallen (Erwartung neu oder ersetzt). Die Punkte folgen den übrigen Häkchen, "
            "die Abgabe ist dort wieder nicht fertig:\n" + _listing(lines)
        )
    if changes.dropped:
        parts.append(
            "Häkchen entfallen ganz, die Punkte bleiben (keine abhakbaren Erwartungen mehr dazu in der Blattwerk-Klausur), "
            "die Abgabe ist dort wieder nicht fertig: " + ", ".join(changes.dropped)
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
