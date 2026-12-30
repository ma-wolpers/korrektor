"""One form for an exam's name, Kurs, Klasse, Fach, Abschlussprüfung and Blattwerk-Klausur - asked together, never as a chain of single prompts.

User rule: dialogs that ask one thing each must not follow one another; they
are combined into one window. This module is the single source of the exam
detail fields (labels, keys, the name check), used by "Neue Klausur" (one
exam), the PDF import (one section per exam, all in one window) and
"Klausurdaten bearbeiten" (plus the folder field there).

The optional "Blattwerk-Klausur" field (path with "Durchsuchen…") is checked
by a `CatalogLinkReader` (one per form): an unusable `.kbw` is reported
below the field and the form stays open; after OK the caller takes the
link that was read from the same reader (`reader.link_for(details.catalog_path)`).
Without a catalog source (Korrektor started on its own, `CatalogLinkReader.can_link`)
the field is left out and the path of the edited exam stays as it was, so its stored
catalog keeps working.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from stammbuch.course_key import CourseKey

from korrektor.adapters.gui.catalog_link_reader import CatalogLinkReader
from korrektor.adapters.gui.dialog_services import formdialog
from korrektor.adapters.gui.import_split_texts import group_name_problem_text
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.core.domain.folder_names import folder_name_for
from korrektor.infrastructure.repositories.file_utils import same_directory
from bw_gui.files import query
from bw_gui.dialogs import ChoiceOption, FileBrowse, FormField, FormSection

NAME_REQUIRED_TEXT = "Bitte einen Namen für die Klausur eingeben."
COURSE_PROBLEM_TEXT = "Bitte wie im Kursplaner: Fachkürzel, Lerngruppe, Halbjahr, z. B. „Mat gr6 26-2“."
_NAME, _COURSE, _CLASS, _SUBJECT, _KIND, _BLATTWERK = "name", "course", "school_class", "subject", "kind", "blattwerk"
_REGULAR, _FINAL = "regular", "final"
_KINDS = (
    ChoiceOption(_REGULAR, "Klausur, Klassenarbeit oder Test"),
    ChoiceOption(_FINAL, "Abschlussprüfung (Löschfrist 2 Jahre länger)"),
)
BLATTWERK_FIELD_LABEL = "Blattwerk-Klausur (optional)"
_KBW_BROWSE = FileBrowse((("Blattwerk-Klausur", "*.kbw"),), "Blattwerk-Klausur wählen")


def _require_name(text: str) -> str | None:
    """Field check of the name: it must not be empty."""
    return None if text.strip() else NAME_REQUIRED_TEXT


def _course_problem(text: str) -> str | None:
    """Field check of the course: empty or a complete course key."""
    try:
        if text.strip():
            CourseKey.parse(text)
    except ValueError:
        return COURSE_PROBLEM_TEXT
    return None


def exam_detail_fields(details: ExamDetails, reader: CatalogLinkReader, *, key_prefix: str = "") -> list[FormField]:
    """Name (required), Kurs, Klasse, Fach, Art and Blattwerk-Klausur as form fields, prefilled from ``details``.

    ``key_prefix`` keeps the keys unique when several exams share one form
    (e.g. ``"0."`` / ``"1."``); read the answers back with `details_from_values`.
    ``reader`` checks and reads the Blattwerk path (see module docstring); without a
    source the field is left out.
    """
    fields = [
        FormField(f"{key_prefix}{_NAME}", "Name", details.name, validate=_require_name),
        FormField(f"{key_prefix}{_COURSE}", "Kurs (optional)", str(details.course or ""), validate=_course_problem),
        FormField(f"{key_prefix}{_CLASS}", "Klasse (nur ohne Kurs)", details.school_class),
        FormField(f"{key_prefix}{_SUBJECT}", "Fach (nur ohne Kurs)", details.subject),
        FormField(f"{key_prefix}{_KIND}", "Art", _FINAL if details.is_final_exam else _REGULAR, choices=_KINDS),
    ]
    if reader.can_link:
        fields.append(FormField(f"{key_prefix}{_BLATTWERK}", BLATTWERK_FIELD_LABEL, details.catalog_path, validate=reader.problem, browse=_KBW_BROWSE))
    return fields


def details_from_values(values: Mapping[str, str], *, key_prefix: str = "", catalog_path: str = "") -> ExamDetails:
    """The stripped `ExamDetails` of a form answer built with `exam_detail_fields`.

    ``catalog_path``: the path when the form had no Blattwerk field (no source): the
    prefill, so an edited exam keeps its link.
    """
    course = values[f"{key_prefix}{_COURSE}"].strip()
    return ExamDetails(
        values[f"{key_prefix}{_NAME}"], values[f"{key_prefix}{_CLASS}"], values[f"{key_prefix}{_SUBJECT}"],
        values.get(f"{key_prefix}{_BLATTWERK}", catalog_path), CourseKey.parse(course) if course else None,
        values[f"{key_prefix}{_KIND}"] == _FINAL,
    ).stripped()


def ask_exam_details(
    title: str, details: ExamDetails, reader: CatalogLinkReader, *, parent: object | None = None
) -> ExamDetails | None:
    """Ask the details of one exam in one window; ``None`` when cancelled."""
    values = formdialog.askform(title, [FormSection(None, exam_detail_fields(details, reader))], parent=parent)
    return None if values is None else details_from_values(values, catalog_path=details.catalog_path)


def ask_many_exam_details(
    title: str, exams: Sequence[tuple[str, ExamDetails]], reader: CatalogLinkReader, *, parent: object | None = None
) -> list[ExamDetails] | None:
    """Ask the details of several exams in one window (one section per exam); ``None`` when cancelled.

    ``exams`` pairs each section heading (e.g. the exam folder name) with the
    prefill. A single exam gets no heading, exactly like `ask_exam_details`.
    """
    prefixes = [f"{index}." for index in range(len(exams))]
    sections = [
        FormSection(heading if len(exams) > 1 else None, exam_detail_fields(details, reader, key_prefix=prefix))
        for prefix, (heading, details) in zip(prefixes, exams)
    ]
    values = formdialog.askform(title, sections, parent=parent)
    if values is None:
        return None
    return [
        details_from_values(values, key_prefix=prefix, catalog_path=details.catalog_path)
        for prefix, (_heading, details) in zip(prefixes, exams)
    ]


FOLDER_EXISTS_TEXT = "Einen Ordner mit diesem Namen gibt es dort schon."
_FOLDER = "folder"


def folder_name_problem(text: str) -> str | None:
    """Field check of a typed exam folder name: it must be usable on disk exactly as typed."""
    usable = folder_name_for(text)
    if usable is None:
        return group_name_problem_text("invalid")
    if usable != text.strip():
        return f"Enthält Zeichen, die in Ordnernamen nicht erlaubt sind – möglich wäre „{usable}“."
    return None


def ask_exam_details_with_folder(
    title: str, details: ExamDetails, folder: Path, reader: CatalogLinkReader, *, parent: object | None = None
) -> tuple[ExamDetails, str] | None:
    """"Klausurdaten bearbeiten": the details and the folder name in one window; ``None`` when cancelled.

    Returns the stripped details and the stripped folder name (unchanged =
    the current name). A name that another folder next to it already has is
    rejected inline; a case-only change of the same folder is allowed.
    """

    def _target_taken(values: Mapping[str, str]) -> tuple[str, str] | None:
        target = folder.with_name(values[_FOLDER].strip())
        if target.name != folder.name and query.exists(target) and not same_directory(target, folder):
            return _FOLDER, FOLDER_EXISTS_TEXT
        return None

    fields = [*exam_detail_fields(details, reader), FormField(_FOLDER, "Ordnername", folder.name, validate=folder_name_problem)]
    values = formdialog.askform(title, [FormSection(None, fields)], validate=_target_taken, parent=parent)
    if values is None:
        return None
    return details_from_values(values, catalog_path=details.catalog_path), values[_FOLDER].strip()

