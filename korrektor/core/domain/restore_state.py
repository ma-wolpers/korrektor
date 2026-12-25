"""Going back to the exam data of an earlier Scan-Werkstatt step (pure).

"Originale wiederherstellen" brings back PDFs *and* the page-bound exam data
that belong to them, because the one is meaningless without the other. It is
only offered while nothing was corrected since (user decision 2026-12-25) -
otherwise points and marks would silently disappear or lie on the wrong page.

What goes back: pages and missing pages, Bereiche, Aufgaben, marks, "ohne
Bewertung", the name field. What stays as it is today: who belongs to the exam
and their names, and everything that does not depend on pages (Klausurname,
Klasse, Notenschlüssel, Blattwerk-Klausur, categories, grades).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from korrektor.core.domain.evaluation_snapshot import EvaluationDigests, changed_kinds
from korrektor.core.domain.models import ExamProject, StudentExam
from korrektor.core.domain.rename_planning import rename_pdf_references
from korrektor.core.domain.submission_roster import remove_submissions, standard_page_count_for
from korrektor.core.domain.task_regions import region_label


def evaluated_since(
    steps: Sequence[tuple[EvaluationDigests, EvaluationDigests]], now: EvaluationDigests, students: Sequence[StudentExam]
) -> list[str]:
    """Whose evaluation changed between or after ``steps``, as lines ``"Anna: Punkte, Markierungen"``.

    Args:
        steps: ``(before, after)`` of every step from the wanted one on, oldest
            first. What a step itself changed (marks move with their page) is
            no correction, so only the gaps between the steps are compared.
        now: Digests of today.
        students: Today's persons; who was deleted meanwhile does not count.
    """
    ends = [after for _before, after in steps]
    starts = [*(before for before, _after in steps[1:]), now]
    lines: list[str] = []
    for student in students:
        kinds = [kind for end, start in zip(ends, starts) for kind in changed_kinds(end, start, student.student_id)]
        if kinds:
            lines.append(f"{student.display_name}: {', '.join(dict.fromkeys(kinds))}")
    return lines


def restored_exam(then: ExamProject, now: ExamProject) -> ExamProject:
    """Today's exam with the page-bound data of ``then`` (see module docstring); neither argument is changed.

    A person added since keeps today's pages. ``updated_at`` stays today's, so
    the conflict check of the repository works as for any other change.
    """
    old = ExamProject.from_dict(then.to_dict())
    today = ExamProject.from_dict(now.to_dict())
    current = {student.student_id: student for student in today.students}
    remove_submissions(old, [student.student_id for student in old.students if student.student_id not in current])
    rename_pdf_references(
        old, {student.pdf_filename: current[student.student_id].pdf_filename for student in old.students}
    )
    earlier = {student.student_id: replace(student, display_name=current[student.student_id].display_name) for student in old.students}
    students = [earlier.get(student.student_id, student) for student in today.students]
    known_categories = {category.category_id for category in today.task_categories}
    assignments = {code: category for code, category in old.task_category_assignments.items() if category in known_categories}
    return replace(
        today,
        students=students,
        standard_page_count=standard_page_count_for(students),
        regions=old.regions,
        tasks=old.tasks,
        unscored_pages=old.unscored_pages,
        pdf_annotations=old.pdf_annotations,
        person_task_completions=[entry for entry in old.person_task_completions if entry.student_id in current],
        task_comments={student_id: texts for student_id, texts in old.task_comments.items() if student_id in current},
        expectation_ticks={student_id: ticks for student_id, ticks in old.expectation_ticks.items() if student_id in current},
        is_reading_complete=old.is_reading_complete,
        name_region=old.name_region,
        name_region_page=old.name_region_page,
        task_category_assignments={**assignments, **today.task_category_assignments},
    )


def lost_by_restoring(restored: ExamProject, now: ExamProject) -> list[str]:
    """German lines for everything of today that is gone after restoring (for the confirmation)."""
    lost: list[str] = []
    kept_regions = {region.region_id for region in restored.regions}
    lost += [f"Bereich {region_label(region)} ({', '.join(region.task_codes)})" for region in now.regions if region.region_id not in kept_regions]
    points = {task.code: task.max_points for task in restored.tasks}
    lost += [f"Aufgabe {task.code}" for task in now.tasks if task.code not in points]
    lost += [f"Aufgabe {task.code}: wieder {points[task.code]:g} statt {task.max_points:g} Punkte" for task in now.tasks if points.get(task.code, task.max_points) != task.max_points]
    if now.name_region is not None and restored.name_region is None:
        lost.append("Namensfeld")
    kept_unscored = set(restored.unscored_pages)
    names = {student.pdf_filename: student.display_name for student in now.students}
    lost += [
        f"{names.get(page.student_pdf, page.student_pdf)}: „ohne Bewertung“ auf Seite {page.page_number}"
        for page in now.unscored_pages
        if page not in kept_unscored
    ]
    gaps = {student.student_id: student.missing_pages for student in restored.students}
    for student in now.students:
        gone = [str(page) for page in student.missing_pages if page not in gaps[student.student_id]]
        if gone:
            lost.append(f"{student.display_name}: eingetragene fehlende Seite {', '.join(gone)}")
    return lost
