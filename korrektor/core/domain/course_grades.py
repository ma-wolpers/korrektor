"""Eingelesene Noten je Person (z. B. Trend- oder Endnote aus Kartograph), für die Feedbackseite.

Die Note wird nicht im Korrektor berechnet, sondern aus einer CSV übernommen
(Kartograph: „Spalte als CSV exportieren“) und unverändert als Text auf die
Feedbackseite geschrieben. Eine Klausur hält höchstens einen solchen Satz mit
einer gemeinsamen Beschriftung (freier Text, vorbelegt mit dem Spaltentitel
der CSV; Entscheidung der Nutzerin 2026-12-21). Ein neues Einlesen ersetzt
den ganzen Satz.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class CourseGradeEntry:
    """Die Note einer Person samt Beschriftung, wie sie auf der Feedbackseite steht ("Trendnote: 2-")."""

    label: str
    value: str


@dataclass(slots=True)
class CourseGrades:
    """Der eingelesene Notensatz einer Klausur.

    Attributes:
        label: Beschriftung auf der Feedbackseite (nie leer, ``normalized`` erzwingt das).
        grade_by_student: ``student_id`` -> Note als Text; leere Werte werden nicht gespeichert.
    """

    label: str
    grade_by_student: dict[str, str] = field(default_factory=dict)

    @classmethod
    def normalized(cls, label: str, grade_by_student: dict[str, str]) -> "CourseGrades | None":
        """Der Satz mit getrimmten Texten ohne leere Werte; ``None``, wenn nichts übrig bleibt oder die Beschriftung leer ist.

        Einzige Stelle, die entscheidet, was gespeichert wird - Einlesen und
        ``from_dict`` laufen beide hier durch.

        Args:
            label: Beschriftung, z. B. "Trendnote".
            grade_by_student: ``student_id`` -> Note (Rohtext).
        """
        clean_label = label.strip()
        grades = {
            str(student_id).strip(): str(value).strip()
            for student_id, value in grade_by_student.items()
            if str(student_id).strip() and str(value).strip()
        }
        if not clean_label or not grades:
            return None
        return cls(label=clean_label, grade_by_student=grades)

    def entry_for(self, student_id: str) -> CourseGradeEntry | None:
        """Note der Person *student_id* mit Beschriftung, ``None`` ohne Note.

        Args:
            student_id: ID der Person in der Klausur.
        """
        value = self.grade_by_student.get(student_id)
        return CourseGradeEntry(self.label, value) if value else None

    def to_dict(self) -> dict[str, Any]:
        """JSON-Form im Klausurdokument (``course_grades``)."""
        return {"label": self.label, "grade_by_student": dict(self.grade_by_student)}

    @classmethod
    def from_dict(cls, raw: Any) -> "CourseGrades | None":
        """Liest die JSON-Form; ``None`` für fehlende, fremde oder leere Daten.

        Args:
            raw: Wert von ``course_grades`` (fehlt in älteren Klausuren).
        """
        if not isinstance(raw, dict) or not isinstance(raw.get("grade_by_student"), dict):
            return None
        return cls.normalized(str(raw.get("label", "")), raw["grade_by_student"])
