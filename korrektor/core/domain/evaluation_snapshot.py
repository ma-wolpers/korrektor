"""What counts as an evaluation of a person, and whether it is still the same (pure).

`evaluation_parts` is the single list of those kinds of data: it decides which
submissions may be deleted (`submission_roster.evaluation_traces`) and, as
digests stored next to the PDF backups, whether anything was corrected since a
Scan-Werkstatt step (`restore_state`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from korrektor.core.domain.models import ExamProject, PdfAnnotation, StudentExam

Scores = Mapping[str, Mapping[str, float]]
"""``{student_id: {task_code: points}}`` from the score CSV."""

EvaluationDigests = dict[str, dict[str, str]]
"""``{student_id: {kind: digest}}``; a person or kind without data has no entry."""


def evaluation_parts(exam: ExamProject, scores: Scores, student: StudentExam) -> dict[str, Any]:
    """``{German kind: its data as JSON-ready value}`` of one person; an empty value = nothing there.

    File names are left out: renaming a person is no evaluation.
    """
    marks = [mark for mark in exam.pdf_annotations if mark.student_pdf == student.pdf_filename]
    return {
        "Punkte": dict(scores.get(student.student_id) or {}),
        "Abhakeliste": exam.expectation_ticks.get(student.student_id) or {},
        "Kommentare": {code: text for code, text in exam.task_comments.get(student.student_id, {}).items() if text.strip()},
        "Fertig-Status": sorted(
            (entry.task_code, entry.is_finished) for entry in exam.person_task_completions if entry.student_id == student.student_id
        ),
        "Markierungen": sorted((_mark_value(mark) for mark in marks), key=lambda value: str(value["annotation_id"])),
        "Auswertungsseite": student.stats_report_appended,
    }


def _mark_value(mark: PdfAnnotation) -> dict[str, Any]:
    """A mark without its file name; an inserted value without its text, which follows the points by itself."""
    value = mark.to_dict()
    value.pop("student_pdf")
    if mark.live_value is not None:
        value.pop("content")
    return value


def evaluation_digests(exam: ExamProject, scores: Scores) -> EvaluationDigests:
    """SHA-256 of every present evaluation part per person - enough to say later *that* and *what kind* of data changed."""
    result: EvaluationDigests = {}
    for student in exam.students:
        parts = {kind: value for kind, value in evaluation_parts(exam, scores, student).items() if value}
        if parts:
            result[student.student_id] = {
                kind: hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest() for kind, value in parts.items()
            }
    return result


def changed_kinds(before: EvaluationDigests, after: EvaluationDigests, student_id: str) -> list[str]:
    """Kinds of a person's evaluation that differ (added, changed or removed)."""
    old, new = before.get(student_id, {}), after.get(student_id, {})
    return [kind for kind in {**old, **new} if old.get(kind) != new.get(kind)]
