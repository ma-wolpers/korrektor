"""One form for an exam's name, Klasse and Fach - asked together, never as a chain of single prompts.

User rule: dialogs that ask one thing each must not follow one another; they
are combined into one window. This module is the single source of the exam
detail fields (labels, keys, the name check), used by "Neue Klausur" (one
exam), the PDF import (one section per exam, all in one window) and
"Klausurdaten bearbeiten" (plus the folder field there).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.adapters.gui.dialog_services import formdialog
from app.core.domain.exam_details import ExamDetails
from bw_gui.dialogs import FormField, FormSection

NAME_REQUIRED_TEXT = "Bitte einen Namen für die Klausur eingeben."
_NAME, _CLASS, _SUBJECT = "name", "school_class", "subject"


def _require_name(text: str) -> str | None:
    """Field check of the name: it must not be empty."""
    return None if text.strip() else NAME_REQUIRED_TEXT


def exam_detail_fields(details: ExamDetails, *, key_prefix: str = "") -> list[FormField]:
    """Name (required), Klasse and Fach (optional) as form fields, prefilled from ``details``.

    ``key_prefix`` keeps the keys unique when several exams share one form
    (e.g. ``"0."`` / ``"1."``); read the answers back with `details_from_values`.
    """
    return [
        FormField(f"{key_prefix}{_NAME}", "Name", details.name, validate=_require_name),
        FormField(f"{key_prefix}{_CLASS}", "Klasse (optional)", details.school_class),
        FormField(f"{key_prefix}{_SUBJECT}", "Fach (optional)", details.subject),
    ]


def details_from_values(values: Mapping[str, str], *, key_prefix: str = "") -> ExamDetails:
    """The stripped `ExamDetails` of a form answer built with `exam_detail_fields`."""
    return ExamDetails(
        values[f"{key_prefix}{_NAME}"], values[f"{key_prefix}{_CLASS}"], values[f"{key_prefix}{_SUBJECT}"]
    ).stripped()


def ask_exam_details(title: str, details: ExamDetails, *, parent: object | None = None) -> ExamDetails | None:
    """Ask name, Klasse and Fach of one exam in one window; ``None`` when cancelled."""
    values = formdialog.askform(title, [FormSection(None, exam_detail_fields(details))], parent=parent)
    return None if values is None else details_from_values(values)


def ask_many_exam_details(
    title: str, exams: Sequence[tuple[str, ExamDetails]], *, parent: object | None = None
) -> list[ExamDetails] | None:
    """Ask the details of several exams in one window (one section per exam); ``None`` when cancelled.

    ``exams`` pairs each section heading (e.g. the exam folder name) with the
    prefill. A single exam gets no heading, exactly like `ask_exam_details`.
    """
    prefixes = [f"{index}." for index in range(len(exams))]
    sections = [
        FormSection(heading if len(exams) > 1 else None, exam_detail_fields(details, key_prefix=prefix))
        for prefix, (heading, details) in zip(prefixes, exams)
    ]
    values = formdialog.askform(title, sections, parent=parent)
    if values is None:
        return None
    return [details_from_values(values, key_prefix=prefix) for prefix in prefixes]
