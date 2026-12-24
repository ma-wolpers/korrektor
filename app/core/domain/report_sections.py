"""Bausteine der Feedbackseite (Auswertungsseite): die eine Quelle für Schlüssel, Reihenfolge und Namen.

Die Feedbackseite (``student_result_report_renderer``) zeichnet nur die
gewählten Bausteine; der Sammelexport bietet sie als Häkchen in dieser
Reihenfolge an. Vorher standen die Schlüssel doppelt (Menge im Renderer,
Liste mit Beschriftungen im Sammelexport-Fenster) und als lose Textliterale
in beiden; neue Bausteine kommen nur noch hier dazu.
"""

from __future__ import annotations

from dataclasses import dataclass

SECTION_SUMMARY = "summary"
"""Kopfzeile: Gesamtpunkte und Note."""
SECTION_COURSE_GRADE = "course_grade"
"""Eingelesene Note (z. B. Trendnote aus dem Kartograph), nur wenn die Person eine hat."""
SECTION_TASKS = "tasks"
"""Tabelle pro Aufgabe."""
SECTION_CATEGORIES = "categories"
"""Tabelle pro Kategorie."""
SECTION_CHART = "chart"
"""Kompetenzgrad-Diagramm."""


@dataclass(frozen=True, slots=True)
class ReportSection:
    """Ein Baustein der Feedbackseite.

    Attributes:
        key: Interner Schlüssel (``SECTION_*``), wie ihn ``sections=`` erwartet.
        label: Name in der Oberfläche (Häkchen im Sammelexport).
    """

    key: str
    label: str


REPORT_SECTIONS: tuple[ReportSection, ...] = (
    ReportSection(SECTION_SUMMARY, "Gesamt/Note"),
    ReportSection(SECTION_COURSE_GRADE, "Eingelesene Note"),
    ReportSection(SECTION_TASKS, "Pro Aufgabe"),
    ReportSection(SECTION_CATEGORIES, "Pro Kategorie"),
    ReportSection(SECTION_CHART, "Kompetenzgrad-Diagramm"),
)
"""Alle Bausteine in der Reihenfolge, in der der Sammelexport sie anbietet."""

ALL_REPORT_SECTIONS: frozenset[str] = frozenset(section.key for section in REPORT_SECTIONS)
"""Schlüssel aller Bausteine: Vorgabe für „Feedbackseite anhängen“ und den Einzelexport (alles zeigen)."""
