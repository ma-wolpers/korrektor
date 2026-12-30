"""Texts of the Blattwerk addon (one place, German with umlauts)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.core.domain.grading_catalog import Expectation, points_text
from korrektor.core.domain.catalog_sync import CatalogChanges
from korrektor.core.domain.catalog_tasks import CatalogDeviation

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
EDIT_TITLE = "Erwartungshorizont bearbeiten"
EDIT_STALE_TEXT = (
    "Die Blattwerk-Klausur wurde seit dem letzten Einlesen geändert. Zum Bearbeiten muss der Korrektor sie zuerst neu einlesen. Jetzt einlesen?"
)
EDIT_NOTATION_TEXT = "Schreibweise wie in Blattwerk: *kursiv*, $Formel$. Ohne Punkte ist eine Zeile nur ein Hinweis."
EDIT_CHANGED_TEXT = (
    "Die Blattwerk-Klausur wurde geändert, während dieses Fenster offen war. Es wurde nichts gespeichert. "
    "Eigene Texte bei Bedarf kopieren, dann das Fenster schließen und neu öffnen."
)
EDIT_BUSY_TEXT = "Die Blattwerk-Klausur wird gerade geändert. Bitte noch einmal versuchen."
LAYOUT_TITLE = "Lage der Aufgaben fehlt"
LAYOUT_OPEN_LABEL = "In Blattwerk öffnen"
LAYOUT_OPEN_DETAIL = "Die Klausur erscheint im Blattwerk-Modul; dort als PDF exportieren."
LAYOUT_LATER_LABEL = "Später"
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
        parts.append("In Blattwerk andere Punkte als in dieser Klausur:\n" + bullet_listing(lines, _LIST_LIMIT))
    if changes.over_max:
        lines = [f"{display_names.get(student, student)}, {code}: {points_text(points)} von jetzt {points_text(maximum)} P" for student, code, points, maximum in changes.over_max]
        parts.append("Bewertungen über dem neuen Höchstwert (bitte nachkorrigieren, sie bleiben stehen):\n" + bullet_listing(lines, _LIST_LIMIT))
    if changes.moved:
        parts.append("Häkchen bleiben, die Erwartungen sind nur umformuliert oder umsortiert: " + ", ".join(changes.moved))
    if changes.lost:
        parts.append(
            "Häkchen entfallen (Erwartung neu oder ersetzt). Die Punkte folgen den übrigen Häkchen, "
            "die Abgabe ist dort wieder nicht fertig:\n" + _lost_listing(changes)
        )
    if changes.dropped:
        parts.append(
            "Häkchen entfallen ganz, die Punkte bleiben (keine abhakbaren Erwartungen mehr dazu in der Blattwerk-Klausur), "
            "die Abgabe ist dort wieder nicht fertig: " + ", ".join(changes.dropped)
        )
    if changes.missing:
        parts.append("Nicht in der Blattwerk-Klausur (bleiben normale Aufgaben): " + ", ".join(changes.missing))
    return "\n\n".join(parts)


def _lost_listing(changes: CatalogChanges) -> str:
    """The expectations whose ticks are dropped, each with the number of people concerned."""
    lines = [
        f"{item.code} „{shortened(item.old.plain, 60)}“ bei {item.ticked_by} {'Person' if item.ticked_by == 1 else 'Personen'}"
        for item in changes.lost
    ]
    return bullet_listing(lines, _LIST_LIMIT)


def edit_consequences_text(
    changes: CatalogChanges,
    rescored: Sequence[tuple[str, str, float, float]],
    scores: Mapping[str, Mapping[str, float]],
    display_names: Mapping[str, str],
) -> str:
    """What saving an edited horizon does to ticks and scores, as a question ("" = nothing to ask).

    Only consequences of the edit itself: points that already differed between
    exam and `.kbw` are not brought up again.

    Args:
        changes: The edit's `catalog_changes`.
        rescored: `tick_scores` after the edit: ``(student_id, code, new points, maximum)``.
        scores: The recorded points before.
        display_names: student_id -> name.
    """
    parts = []
    if changes.lost:
        parts.append("Diese Erwartungen sind abgehakt. Ihre Häkchen entfallen, die Aufgabe ist dort wieder nicht fertig:\n" + _lost_listing(changes))
    if changes.dropped:
        parts.append(
            f"{', '.join(changes.dropped)}: Ohne Erwartungen mit Punkten entfallen alle Häkchen, "
            "die Aufgabe ist dort wieder nicht fertig. Die Punkte bleiben."
        )
    if rescored:
        lines = []
        for student, code, points, _maximum in rescored:
            old = scores.get(student, {}).get(code)
            lines.append(f"{display_names.get(student, student)}, {code}: {'–' if old is None else points_text(old)} → {points_text(points)} P")
        parts.append("Die Punkte folgen den Häkchen und ändern sich:\n" + bullet_listing(lines, _LIST_LIMIT))
    return "\n\n".join([*parts, "Trotzdem speichern?"]) if parts else ""


def edited_status(name: str, rescored: int, warnings: Sequence[str], backup_problem: str | None) -> str:
    """Status line after saving an edited horizon: rescored people, Blattwerk's new warnings, a failed backup."""
    parts = [f"Erwartungshorizont {name} gespeichert"]
    if rescored:
        parts.append(f"{rescored} Bewertung(en) aus den Häkchen neu berechnet")
    if backup_problem:
        parts.append(f"Sicherungskopie fehlgeschlagen: {backup_problem}")
    parts.extend(f"Hinweis aus Blattwerk: {warning}" for warning in warnings)
    return " – ".join(parts)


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


def layout_notice_text(message: str) -> str:
    """The notice after linking or re-reading when the printed exam's layout is missing or outdated; ``message`` from the source."""
    return (
        "Punkte und Erwartungen sind übernommen. Wo die Aufgaben auf dem Blatt stehen, weiß der Korrektor noch nicht:\n\n"
        f"{message}\n\nNach dem Export: Klausur → {RELOAD_TITLE}."
    )


def unlink_text(tick_count: int) -> str:
    return (
        f"Ohne Blattwerk-Klausur entfallen die Häkchen von {tick_count} Bewertung(en) der Abhakeliste. "
        "Die Punkte bleiben. Trotzdem entfernen?"
    )
