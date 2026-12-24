"""Noten-CSV einlesen und ihre Namen den Klausurpersonen zuordnen (rein, ohne GUI und Datei-I/O).

Die CSV kommt aus Kartographs „Spalte als CSV exportieren“: Kopfzeile
``Name;<Spaltentitel>``, dann je Person ``Vorname[ Nachnamen-Präfix];Wert``.
Der Name ist der (Spitz-)Vorname; nur Namensvettern bekommen so viele
Buchstaben des Nachnamens dazu, bis sie verschieden sind ("Anna M").

Zuordnung (``match_grade_rows``): ein CSV-Name passt zu einem Klausurnamen,
wenn der Klausurname mit denselben Wörtern beginnt ("Anna" -> "Anna Müller",
"Anna Lena" -> "Anna Lena Schmidt") oder, bei mehreren Wörtern, wenn das
letzte CSV-Wort der Anfang eines späteren Worts des Klausurnamens ist
("Anna M" -> "Anna Müller"). Klausurnamen in der Form "Nachname, Vorname"
werden vorher umgedreht. Verglichen wird normalisiert (``name_words``).
Eindeutig zugeordnet wird nur, was ohne Raten passt; alles Übrige klärt der
Zuordnungsdialog (Entscheidung der Nutzerin 2026-12-21).
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Iterable

_DELIMITERS = (";", ",", "\t")
# Vor der Akzent-Entfernung, damit "Müller" und "Mueller" gleich werden.
_TRANSLITERATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_SEPARATORS = re.compile(r"[\s\-_.]+")


class GradeTableError(ValueError):
    """Die CSV lässt sich nicht als Notentabelle lesen; der Text ist für die Nutzerin bestimmt."""


@dataclass(frozen=True, slots=True)
class GradeRow:
    """Eine Datenzeile der CSV: Name und Wert (Wert kann leer sein)."""

    name: str
    value: str


@dataclass(frozen=True, slots=True)
class GradeTable:
    """Die gelesene CSV.

    Attributes:
        value_title: Kopf der Wertespalte (Vorschlag für die Beschriftung, z. B. "Gesamtnote").
        rows: Datenzeilen in Dateireihenfolge, Namen eindeutig.
    """

    value_title: str
    rows: tuple[GradeRow, ...]


def parse_grade_table(text: str) -> GradeTable:
    """Liest den CSV-Text: erste Spalte Name, zweite Spalte Wert, erste Zeile Kopf.

    Der Trenner (Semikolon, Komma oder Tab) wird an der Kopfzeile erkannt;
    weitere Spalten werden ignoriert, Zeilen ohne Namen übersprungen.

    Args:
        text: Dateiinhalt (bereits dekodiert, ohne BOM).

    Raises:
        GradeTableError: keine Kopfzeile mit zwei Spalten, keine Datenzeile oder ein Name doppelt.
    """
    lines = text.splitlines()
    header_line = next((line for line in lines if line.strip()), "")
    delimiter = max(_DELIMITERS, key=header_line.count)
    records = [record for record in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if any(c.strip() for c in record)]
    if not records or len(records[0]) < 2:
        raise GradeTableError("Die Datei braucht eine Kopfzeile mit zwei Spalten: Name und Wert (z. B. „Name;Trendnote“).")
    rows = tuple(
        GradeRow(record[0].strip(), record[1].strip() if len(record) > 1 else "")
        for record in records[1:]
        if record and record[0].strip()
    )
    if not rows:
        raise GradeTableError("Die Datei enthält keine Namen.")
    duplicates = sorted(name for name, count in Counter(row.name for row in rows).items() if count > 1)
    if duplicates:
        raise GradeTableError("Diese Namen kommen mehrfach vor: " + ", ".join(duplicates))
    return GradeTable(value_title=records[0][1].strip(), rows=rows)


def name_words(text: str) -> tuple[str, ...]:
    """Normalisierte Wörter eines Namens: klein, ä/ö/ü/ß ausgeschrieben, Akzente weg, Bindestrich/Punkt trennen.

    "Nachname, Vorname" wird zu "Vorname Nachname" umgedreht.

    Args:
        text: Name aus CSV oder Klausur.

    Examples:
        ``"Anna-Lena Müller"`` -> ``("anna", "lena", "mueller")``; ``"Núñez, José"`` -> ``("jose", "nunez")``.
    """
    if text.count(",") == 1:
        last, first = text.split(",")
        text = f"{first} {last}"
    lowered = text.casefold().translate(_TRANSLITERATION)
    plain = "".join(c for c in unicodedata.normalize("NFKD", lowered) if not unicodedata.combining(c))
    return tuple(word for word in _SEPARATORS.split(plain) if word and not word.isdigit())


def match_strength(csv_name: str, exam_name: str) -> int:
    """Wie gut *csv_name* zu *exam_name* passt; 0 = gar nicht, größer = genauer.

    Ganze Wörter am Anfang zählen je 2 Punkte; das letzte CSV-Wort als
    Anfang eines späteren Klausurworts (Nachnamen-Präfix) zählt 1 Punkt.
    So schlägt "Anna Lena" (4) bei "Anna Lena Schmidt" den Namen "Anna" (2).

    Args:
        csv_name: Name aus der CSV.
        exam_name: Anzeigename der Klausurperson.
    """
    csv_words, exam_words = name_words(csv_name), name_words(exam_name)
    if not csv_words:
        return 0
    if exam_words[: len(csv_words)] == csv_words:
        return 2 * len(csv_words)
    head, prefix = csv_words[:-1], csv_words[-1]
    if head and exam_words[: len(head)] == head and any(word.startswith(prefix) for word in exam_words[len(head):]):
        return 2 * len(head) + 1
    return 0


def match_grade_rows(rows: Iterable[GradeRow], exam_names: dict[str, str]) -> dict[str, str | None]:
    """Ordnet jeder Klausurperson den passenden CSV-Namen zu, soweit das eindeutig ist.

    Eine Person bekommt den CSV-Namen, der für sie am genauesten passt
    (``match_strength``), wenn er allein am genauesten ist und für keine
    andere Person ebenfalls der genaueste ist. Sonst bleibt sie ohne
    Zuordnung (``None``) für den Dialog.

    Args:
        rows: Datenzeilen der CSV.
        exam_names: ``student_id`` -> Anzeigename, in Klausurreihenfolge.

    Returns:
        ``student_id`` -> CSV-Name oder ``None``, für jede Klausurperson.
    """
    names = [row.name for row in rows]
    best: dict[str, tuple[str, ...]] = {}
    for student_id, exam_name in exam_names.items():
        strengths = {name: match_strength(name, exam_name) for name in names}
        top = max(strengths.values(), default=0)
        best[student_id] = tuple(name for name, strength in strengths.items() if top and strength == top)
    claims = Counter(candidates[0] for candidates in best.values() if len(candidates) == 1)
    return {
        student_id: candidates[0] if len(candidates) == 1 and claims[candidates[0]] == 1 else None
        for student_id, candidates in best.items()
    }


def assignment_problem(assignment: dict[str, str | None], exam_names: dict[str, str]) -> str | None:
    """Prüft die Zuordnung aus dem Dialog: kein CSV-Name darf zwei Personen gehören.

    Args:
        assignment: ``student_id`` -> CSV-Name oder ``None``.
        exam_names: ``student_id`` -> Anzeigename (für die Meldung).

    Returns:
        Meldungstext oder ``None``, wenn alles passt.
    """
    owners: dict[str, list[str]] = {}
    for student_id, name in assignment.items():
        if name is not None:
            owners.setdefault(name, []).append(exam_names.get(student_id, student_id))
    clashes = [f"„{name}“: {', '.join(people)}" for name, people in owners.items() if len(people) > 1]
    if clashes:
        return "Jeder CSV-Name darf nur einer Person gehören:\n" + "\n".join(clashes)
    return None
