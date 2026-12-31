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

from korrektor.core.domain.evaluation_snapshot import evaluation_parts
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


def append_pages(student: StudentExam, page_count: int) -> None:
    """``student``'s PDF grew at its end to ``page_count`` real pages: the new ones get the places behind the last one (in place).

    They replace what an earlier Nachscan had added (`StudentExam.added_pages`):
    only the last one is still to be checked. Without any new page nothing changes.
    """
    last = student.place_count
    if page_count <= student.pdf_page_count:
        return
    student.pdf_page_count = page_count
    student.added_pages = tuple(range(last + 1, student.place_count + 1))


def adopt_page_counts(exam: ExamProject, actual_by_student: Mapping[str, int]) -> None:
    """Let the exam data follow the real page numbers of PDFs that changed outside Korrektor (in place).

    More pages than known: the additional ones get places at the end, as with
    a Nachscan. Fewer: which ones are missing is unknown, so the last places
    become missing pages - every place stays, and with it all Bereiche; the
    user moves the gaps to where they belong.

    GRENZE: Only the number is adopted. If the pages also changed their order,
    marks and Bereiche lie on the wrong ones.

    Args:
        exam: The exam to change.
        actual_by_student: ``{student_id: pages of the scan in the PDF}``.
    """
    for student in exam.students:
        actual = actual_by_student.get(student.student_id)
        if actual is None:
            continue
        gone = student.pages()[actual:]
        if gone:
            student.missing_pages = tuple(sorted((*student.missing_pages, *gone)))
            student.added_pages = tuple(page for page in student.added_pages if page not in gone)
            student.pdf_page_count = actual
        append_pages(student, actual)
    exam.standard_page_count = standard_page_count_for(exam.students)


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
    """Append ``students`` to ``exam`` and recompute its Standardseiten (in place); all their pages count as added."""
    for student in students:
        student.added_pages = tuple(student.pages())
        exam.students.append(student)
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
    return [kind for kind, value in evaluation_parts(exam, scores, student).items() if value]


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
