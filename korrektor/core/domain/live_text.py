"""Current text of a Punkte-/Prozent-/Noten-Superposition mark (pure, no GUI).

One computation for placing (`UiIntentControllerSuperpositionMixin`), the
correction preview and the PDF write-back, so a mark always shows the
value of the points recorded *now*, never the one from the moment it was
placed. Sums follow the Auswertung's one sum rule (`student_result._summarize`
via `compute_student_result`): bonus tasks add to the achieved points but not
to the maximum, and any unscored task makes the value unavailable. Tasks whose
page is missing in the person's scan are left out (`StudentAbsence`).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

from korrektor.core.domain.grading_scale import GradingScaleSnapshot
from korrektor.core.domain.model_students import LIVE_GRADE, LIVE_POINTS, LIVE_PERCENT, LiveValue
from korrektor.core.domain.models import ExamProject, PdfAnnotation, TaskDefinition
from korrektor.core.domain.student_absence import StudentAbsence, student_absence
from korrektor.core.domain.student_result import compute_student_result

NOTHING_TO_SHOW = "–"
"""Text of a value whose tasks are all missing in the person's scan."""


@dataclass(frozen=True)
class LiveText:
    """The text to show, or ``None`` with a German ``problem`` ("es fehlt die Bewertung von 2B")."""

    text: str | None
    problem: str = ""


def live_text(
    value: LiveValue,
    *,
    tasks: Sequence[TaskDefinition],
    scores_by_task: dict[str, float],
    grading_scale_snapshot: GradingScaleSnapshot | None,
    absence: StudentAbsence,
) -> LiveText:
    """Compute the current text of one person's mark from ``value`` and that person's points.

    - ``points``: achieved sum of the selected tasks, "7" or "7/10" (``show_max``).
    - ``percent``: achieved / maximum of the selection, rounded like the
      Auswertung ("75 %"); the whole exam gives exactly the Auswertung's value.
    - ``grade``: the exam-wide grade of the Notenschlüssel (always all tasks).

    The maximum leaves out bonus tasks; a selection of only bonus tasks uses
    their own maxima instead (else "7/0"). ``tasks`` are the exam's tasks; a
    selected code that no longer exists is a problem, not silently skipped.
    Tasks missing in the scan (``absence``) count like in the Auswertung; a
    value without any task left is "–" (not a problem, else nobody else would
    get theirs either). Nothing is computed while such a task may still be
    on an unassigned page.
    """
    by_code = {task.code: task for task in tasks}
    if value.kind == LIVE_GRADE or not value.task_codes:
        selected = list(tasks)
    else:
        gone = [code for code in value.task_codes if code not in by_code]
        if gone:
            return LiveText(None, f"Aufgabe {', '.join(gone)} gibt es nicht mehr")
        selected = [by_code[code] for code in value.task_codes]
    if value.kind == LIVE_GRADE and grading_scale_snapshot is None:
        return LiveText(None, "der Klausur ist kein Notenschlüssel zugeordnet")
    if absence.undecided([task.code for task in selected]):
        return LiveText(None, "sind Seiten noch keiner Aufgabe zugeordnet")
    selected = [task for task in selected if task.code not in absence.tasks]
    if not selected:
        return LiveText(NOTHING_TO_SHOW)
    unscored = [task.code for task in selected if task.code not in scores_by_task]
    if unscored:
        return LiveText(None, f"es fehlt die Bewertung von Aufgabe {', '.join(unscored)}")

    result = compute_student_result(
        student_id="",
        display_name="",
        scores_by_task=scores_by_task,
        all_tasks=selected,
        categories=[],
        category_assignments={},
        grading_scale_snapshot=grading_scale_snapshot if value.kind == LIVE_GRADE else None,
        course_grade=None,  # live marks show computed values only
        class_notes={},
        absence=absence,  # `selected` holds only tasks that are there
    )
    achieved = result.total_achieved_points
    if achieved is None:
        return LiveText(None, "es fehlt eine Bewertung")
    max_points = result.total_max_points or sum(task.max_points for task in selected)

    if value.kind == LIVE_POINTS:
        return LiveText(f"{achieved:g}/{max_points:g}" if value.show_max else f"{achieved:g}")
    if max_points <= 0:
        return LiveText(None, "es gibt keine bewertbaren Punkte")
    if value.kind == LIVE_PERCENT:
        return LiveText(f"{achieved / max_points * 100:.0f} %")
    if result.grade_label is None:
        return LiveText(None, "die Punktzahl liegt unter der niedrigsten Schwelle des Notenschlüssels")
    return LiveText(result.grade_label)


def current_live_texts(exam: ExamProject, scores: dict[str, dict[str, float]]) -> dict[str, LiveText]:
    """`live_text` of every mark with a `LiveValue`, by ``annotation_id`` (marks of unknown PDFs are skipped).

    ``scores`` is ``{student_id: {task_code: points}}`` as loaded from the
    score repository; shared by the correction preview and the PDF export.
    """
    student_by_pdf = {student.pdf_filename: student for student in exam.students}
    absences: dict[str, StudentAbsence] = {}
    texts: dict[str, LiveText] = {}
    for annotation in exam.pdf_annotations:
        student = student_by_pdf.get(annotation.student_pdf)
        if annotation.live_value is None or student is None:
            continue
        points = scores.get(student.student_id, {})
        if student.student_id not in absences:
            absences[student.student_id] = student_absence(exam, student, points)
        texts[annotation.annotation_id] = live_text(
            annotation.live_value,
            tasks=exam.tasks,
            scores_by_task=points,
            grading_scale_snapshot=exam.grading_scale_snapshot,
            absence=absences[student.student_id],
        )
    return texts


def with_current_live_texts(
    exam: ExamProject, scores: dict[str, dict[str, float]]
) -> tuple[list[PdfAnnotation], list[tuple[PdfAnnotation, str]]]:
    """The marks of ``exam`` as they belong in the PDF now, and the ones whose value is missing.

    Returns ``(annotations, problems)``: ``annotations`` is a new list in exam
    order; a mark whose current text differs is a copy with that text, every
    other mark is the *same* object (``is`` tells whether anything changed).
    A mark whose value cannot be computed now keeps its last text and is
    listed in ``problems`` as ``(mark, why)``. ``exam`` itself is not touched:
    "PDFs jetzt schreiben" saves the result (`refresh_live_contents`), the
    background writer only stamps it.
    """
    texts = current_live_texts(exam, scores)
    annotations: list[PdfAnnotation] = []
    problems: list[tuple[PdfAnnotation, str]] = []
    for annotation in exam.pdf_annotations:
        result = texts.get(annotation.annotation_id)
        if result is not None and result.text is None:
            problems.append((annotation, result.problem))
        elif result is not None and result.text != annotation.content:
            annotation = replace(annotation, content=result.text)
        annotations.append(annotation)
    return annotations, problems
