"""Texte zu den Löschfristen: Dialogeinträge und die Texte der Sichtprüfung (ohne Tk).

Was aus der Frist selbst folgt (Zustand, Reihenfolge, Hinweiszeile), steht in
``stammbuch.retention_texts``.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date

from stammbuch.retention import RetentionState
from stammbuch.retention_texts import is_shown, state_text, suggested_deferral, urgency

from bw_gui.dialogs import RetentionItem as DialogItem

from korrektor.core.domain.exam_anonymization import AnonymizedExam
from korrektor.core.domain.exam_retention import ExamRetention

TITLE = "Löschfristen"
NOTICE = (
    "Nicht erreicht werden: Exporte in anderen Ordnern, ältere Fassungen der Cloud, Kopien auf Backup-Laufwerken "
    "und anderen Rechnern. Dateien im Klausurordner, die Korrektor nicht kennt, bleiben liegen und werden danach genannt."
)
SCRAMBLED_NOTICE = (
    " Ohne Namen ist nicht sicher anonym: An der Handschrift lassen sich Personen vielleicht erkennen. "
    "Vor dem Löschen siehst du alle neuen Seiten."
)
_DELETED = ("Namen und eingelesene Noten", "PDFs mit den Arbeiten", "Sicherungen der PDFs", "Punkte-Export im Klausurordner")
_SCRAMBLED = ("Aufgabenbereiche ohne Namensfeld als neue PDFs", "Punkte, Kommentare und Häkchen mit Zufallskürzeln")


def dialog_items(items: Iterable[ExamRetention], scrambled: Collection[str], today: date) -> list[DialogItem]:
    """Einträge für den Dialog von bw-gui: fällige zuerst, laufende fehlen.

    Args:
        items: Alle Klausuren mit Frist.
        scrambled: IDs der Klausuren, von denen verwürfelte Daten bleiben.
        today: Heutiger Tag.
    """
    shown = sorted((item for item in items if is_shown(item.status)), key=lambda item: (*urgency(item.status), item.label.casefold()))
    return [
        DialogItem(
            key=item.key,
            label=item.label,
            state=state_text(item.status) + (" (nach dem Anlagedatum, kein Kurs eingetragen)" if item.is_estimated else ""),
            deleted=_DELETED if item.exam_id in scrambled else ("Punkte und Kommentare", *_DELETED),
            remains=_SCRAMBLED if item.exam_id in scrambled else (),
            can_delete=item.status.state is RetentionState.DUE,
            suggested_until=suggested_deferral(item.status, today),
        )
        for item in shown
    ]


def review_texts(result: AnonymizedExam) -> list[tuple[str, list[str]]]:
    """Alle Texte, die bleiben, als Abschnitte (Überschrift, Zeilen): erst die mit ersetzten Namen.

    Args:
        result: Die Klausur ohne Personen.
    """
    replaced = {hit.text for hit in result.replaced_names}
    comments = [text for texts in result.exam.task_comments.values() for text in texts.values()]
    comments += [note.text for note in result.exam.task_notes.values()]
    comments += [mark.content for mark in result.exam.pdf_annotations if mark.is_free_text]
    others = sorted({text for text in comments if text.strip()} - replaced, key=str.casefold)
    sections = [
        ("Name der Klausur", [result.exam.exam_name]),
        ("Namen ersetzt", [f"{hit.place} ({', '.join(hit.words)}): {hit.text}" for hit in result.replaced_names]),
        ("Übrige Kommentare", others),
    ]
    return [(heading, lines) for heading, lines in sections if lines]


def foreign_files_text(foreign: dict[str, list[str]]) -> str:
    """Meldung zu Dateien, die liegen geblieben sind.

    Args:
        foreign: Dateinamen je Klausur.
    """
    listing = "\n\n".join(f"{name}:\n" + "\n".join(f"• {file}" for file in files) for name, files in foreign.items())
    return f"Diese Dateien im Klausurordner kennt Korrektor nicht. Enthalten sie Namen oder Arbeiten, lösche sie bitte selbst.\n\n{listing}"
