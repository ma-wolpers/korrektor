"""Texts of "Kreuze lesen" (Schulpilot Stufe 2.12): the one question about hand points and the one message after (pure)."""

from __future__ import annotations

from collections.abc import Mapping

from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.core.domain.checkbox_reading import ReadPlan
from korrektor.core.domain.grading_catalog import points_text

TITLE = "Kreuze lesen"

NOTHING_TO_READ = (
    "Diese Klausur hat keine Ankreuzkästchen aus Blattwerk, oder ihre gedruckte Fassung fehlt bzw. ist veraltet. "
    "Nach dem Export in Blattwerk: Klausur → Aus Blattwerk neu einlesen."
)


def hand_points_question(plan: ReadPlan, names: Mapping[str, str]) -> str:
    """The one question when read points differ from stored ones (``Ja`` = take the read ones, ``Nein`` = keep)."""
    lines = [f"{names.get(sid, sid)} {code}: {points_text(stored)} → {points_text(points)} P" for sid, code, points, stored in plan.hand]
    return (
        f"Bei {len(plan.hand)} Aufgabe(n) stehen schon andere Punkte:\n{bullet_listing(lines)}\n\n"
        "Ja: die gelesenen Punkte übernehmen. Nein: die gespeicherten behalten. Abbrechen: nichts übernehmen."
    )


def reading_status(written: int, plan: ReadPlan) -> str:
    """The status line after reading."""
    unclear = sum(len(codes) for codes in plan.unclear.values())
    return f"{TITLE}: {written} Punktwert(e) übernommen, {unclear} zu prüfen – „Fertig“ setzt du selbst"


def reading_message(plan: ReadPlan, names: Mapping[str, str]) -> str:
    """What the teacher should look at after reading; ``""`` when there is nothing (the status line is enough)."""
    parts = []

    def per_person(title: str, items: Mapping[str, list], text=str) -> None:
        """One block: a title, then one line per person with their entries."""
        if items:
            lines = [names.get(sid, sid) + ": " + ", ".join(text(item) for item in values) for sid, values in items.items()]
            parts.append(f"{title}\n{bullet_listing(lines)}")

    per_person("Zu prüfen (Kästchen unklar, keine Punkte eingetragen):", plan.unclear)
    per_person("Seite fehlt im Scan:", plan.missing_pages, lambda page: f"Seite {page}")
    per_person("Schon „fertig“, nicht verändert:", plan.finished)
    per_person("Gewählter Wahlteil:", plan.chosen_parts)
    if plan.not_cut:
        parts.append(f"Noch ohne Bereich im Zuschnitt: {', '.join(plan.not_cut)}")
    if plan.unknown_scoring:
        parts.append(f"Unbekannte Ankreuz-Wertung in Blattwerk: {', '.join(plan.unknown_scoring)}")
    return "\n\n".join(parts)
