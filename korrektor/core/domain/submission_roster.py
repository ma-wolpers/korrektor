"""Who belongs to an exam: build, add and remove submissions (one PDF = one person).

Single source for the rule "PDF file -> `StudentExam`" (`build_student`) and for
the Standardseiten rule (`standard_page_count_for`): `CreateExamUseCase` and the
later "Abgaben nachtragen/löschen" use cases share them, so a submission added
afterwards looks exactly like one created with the exam.

Deleting is only allowed for *unbewertete* submissions (user rule):
`evaluation_traces` names everything that counts as an evaluation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from korrektor.core.domain.models import ExamProject, StudentExam
from korrektor.infrastructure.repositories.file_utils import slugify


def build_student(pdf_filename: str, page_count: int, display_name: str = "") -> StudentExam:
    """Create the person for one submission PDF.

    Args:
        pdf_filename: File name inside the exam folder (``Anna_Müller.pdf``).
        page_count: Pages of that PDF.
        display_name: Name typed in the import wizard; empty = the file stem.

    Returns:
        A `StudentExam` whose ``student_id`` is ``slugify(stem)`` - the id the
        score CSV and all per-person data are keyed by.
    """
    stem = Path(pdf_filename).stem
    return StudentExam(
        student_id=slugify(stem),
        display_name=display_name.strip() or stem,
        pdf_filename=pdf_filename,
        pdf_page_count=page_count,
    )


def standard_page_count_for(students: Iterable[StudentExam]) -> int:
    """Standardseiten of an exam: the smallest place count of its submissions, missing pages included (0 without any)."""
    counts = [student.place_count for student in students]
    return min(counts) if counts else 0


def uneven_page_counts(students: Iterable[StudentExam]) -> bool:
    """True if the PDFs differ in length and nobody has said yet that pages are missing.

    Often just an extra sheet, but a missing page looks the same and would put
    all later pages of that person on the wrong place.
    """
    students = list(students)
    return len({student.pdf_page_count for student in students}) > 1 and not any(student.missing_pages for student in students)


@dataclass(slots=True)
class AddPlan:
    """Result of `plan_new_submissions`.

    Attributes:
        new_students: Persons to append (folder order).
        conflicts: Human-readable problems; when not empty nothing may be added
            (a duplicate ``student_id`` would merge two people's scores).
    """

    new_students: list[StudentExam] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


def plan_new_submissions(
    exam: ExamProject,
    scan_entries: Iterable[tuple[str, int]],
) -> AddPlan:
    """Find the folder PDFs that are not yet a person of ``exam``.

    Args:
        exam: The open exam.
        scan_entries: ``(pdf_filename, page_count)`` of every PDF in the folder.

    Returns:
        An `AddPlan`. A file whose id is already taken (by an existing person or
        another new file, e.g. ``Anna Müller.pdf`` vs. ``Anna_Müller.pdf``) is a
        conflict - it is never renamed or suffixed silently.
    """
    known_files = {student.pdf_filename for student in exam.students}
    owner_by_id = {student.student_id: student.pdf_filename for student in exam.students}
    plan = AddPlan()
    for pdf_filename, page_count in scan_entries:
        if pdf_filename in known_files:
            continue
        student = build_student(pdf_filename, page_count)
        owner = owner_by_id.get(student.student_id)
        if owner is not None:
            plan.conflicts.append(f"{pdf_filename}: gleiche Kennung wie {owner}")
            continue
        owner_by_id[student.student_id] = pdf_filename
        plan.new_students.append(student)
    return plan


def add_submissions(exam: ExamProject, students: Iterable[StudentExam]) -> None:
    """Append ``students`` to ``exam`` and recompute its Standardseiten (in place)."""
    exam.students.extend(students)
    exam.standard_page_count = standard_page_count_for(exam.students)


def evaluation_traces(exam: ExamProject, scores: Mapping[str, Mapping[str, float]], student_id: str) -> list[str]:
    """Everything that makes a submission *bewertet* (empty list = may be deleted).

    Args:
        exam: The exam.
        scores: ``{student_id: {task_code: points}}`` from the score CSV.
        student_id: The person to check.

    Returns:
        Short German reasons, e.g. ``["Punkte", "Markierungen"]``. Zuschnitt data
        (Einzelseiten-Bereiche, "ohne Bewertung") is *not* an evaluation; it is
        removed together with the person (`remove_submissions`).
    """
    student = next((item for item in exam.students if item.student_id == student_id), None)
    if student is None:
        return []
    checks = (
        ("Punkte", bool(scores.get(student_id))),
        ("Abhakeliste", bool(exam.expectation_ticks.get(student_id))),
        ("Kommentare", any(text.strip() for text in exam.task_comments.get(student_id, {}).values())),
        ("Fertig-Status", any(entry.student_id == student_id for entry in exam.person_task_completions)),
        ("Markierungen", any(mark.student_pdf == student.pdf_filename for mark in exam.pdf_annotations)),
        ("Auswertungsseite", student.stats_report_appended),
    )
    return [label for label, present in checks if present]


def remove_submissions(exam: ExamProject, student_ids: Iterable[str]) -> list[StudentExam]:
    """Remove persons with their Zuschnitt data (Einzelseiten-Bereiche, "ohne Bewertung") in place.

    Callers must have checked `evaluation_traces` first; evaluation data is not
    touched here. Standardseiten are recomputed.

    Returns:
        The removed `StudentExam` entries (their PDFs are the caller's business).
    """
    ids = set(student_ids)
    removed = [student for student in exam.students if student.student_id in ids]
    pdfs = {student.pdf_filename for student in removed}
    exam.students = [student for student in exam.students if student.student_id not in ids]
    exam.regions = [region for region in exam.regions if region.student_pdf not in pdfs]
    exam.unscored_pages = [page for page in exam.unscored_pages if page.student_pdf not in pdfs]
    exam.standard_page_count = standard_page_count_for(exam.students)
    return removed
