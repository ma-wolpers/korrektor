"""Splitting a Sammel-PDF into an existing exam: who gets pages appended, who is new (pure).

The import wizard plans output files per typed name (`pdf_split_naming`). For
an existing exam each of them is either a *new* submission or a *Nachscan*:
the name belongs to someone who is already in the exam, so the pages go to
the end of that person's PDF. Everything that cannot be decided without
guessing is a problem, found before a single file is written.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from korrektor.core.domain.models import ExamProject, StudentExam
from korrektor.core.domain.pdf_split_naming import PageRange, PlannedSplitFile, section_name_key
from korrektor.core.domain.submission_roster import add_submissions, append_pages, build_student
from korrektor.infrastructure.repositories.file_utils import build_pdf_filename_from_name


@dataclass(frozen=True, slots=True)
class PageAppend:
    """Pages of the Sammel-PDF (1-based, inclusive ranges) that go to the end of ``student``'s PDF."""

    student: StudentExam
    page_ranges: tuple[PageRange, ...]


@dataclass(frozen=True, slots=True)
class ExamImportPlan:
    """Result of `plan_exam_import`; with ``problems`` (German, one line each) nothing may be written."""

    new_files: tuple[PlannedSplitFile, ...]
    appends: tuple[PageAppend, ...]
    problems: tuple[str, ...]


def find_students(students: Iterable[StudentExam], name: str) -> list[StudentExam]:
    """Persons a typed name means: same display name (case and spacing ignored) or same PDF file name.

    The file name counts too, because a submission taken from a folder may
    be shown as ``Anna_Müller`` while the teacher types ``Anna Müller``.
    More than one hit means the name is ambiguous. An empty name finds nobody.
    """
    key = section_name_key(name)
    if not key:
        return []
    filename = (build_pdf_filename_from_name(name) or "").casefold()
    return [s for s in students if section_name_key(s.display_name) == key or s.pdf_filename.casefold() == filename]


def plan_exam_import(exam: ExamProject, files: Sequence[PlannedSplitFile]) -> ExamImportPlan:
    """Sort the planned files into Nachscans and new submissions of ``exam``.

    Problems: the name fits several persons; two different typed names mean
    the same person; the person has an appended Auswertungsseite (it must
    stay the last page); a new submission would get the id of someone else
    (their scores would merge).
    """
    new_files: list[PlannedSplitFile] = []
    appends: dict[str, PageAppend] = {}
    typed_for: dict[str, str] = {}
    problems: list[str] = []
    owner_by_id = {student.student_id: student.display_name for student in exam.students}
    for planned in files:
        found = find_students(exam.students, planned.display_name)
        if len(found) > 1:
            problems.append(f"„{planned.display_name}“ passt auf mehrere Abgaben: {', '.join(s.pdf_filename for s in found)}")
        elif found:
            student = found[0]
            if student.student_id in appends:
                problems.append(f"„{typed_for[student.student_id]}“ und „{planned.display_name}“ meinen beide {student.display_name}")
            elif student.stats_report_appended:
                problems.append(f"{student.display_name}: Auswertungsseite zuerst entfernen (Auswertung → von der PDF entfernen)")
            appends.setdefault(student.student_id, PageAppend(student, planned.page_ranges))
            typed_for.setdefault(student.student_id, planned.display_name)
        else:
            student_id = build_student(planned.filename, 0).student_id
            if student_id in owner_by_id:
                problems.append(f"„{planned.display_name}“: gleiche Kennung wie {owner_by_id[student_id]}")
            owner_by_id.setdefault(student_id, planned.display_name)
            new_files.append(planned)
    return ExamImportPlan(tuple(new_files), tuple(appends.values()), tuple(problems))


def apply_exam_import(exam: ExamProject, plan: ExamImportPlan, appended_page_counts: Mapping[str, int]) -> None:
    """Enter the written pages into ``exam`` (in place): new page counts, new persons (`add_submissions` recomputes the Standardseiten).

    Existing page numbers stay valid because Nachscans are appended at the
    end (behind the last place, known missing pages stay missing), so marks, Bereiche and scores need no change.
    The new pages are noted as added (`submission_roster.append_pages`).

    Args:
        exam: The exam to change.
        plan: The executed plan (without problems).
        appended_page_counts: ``{pdf_filename: real pages after appending}``.
    """
    for student in exam.students:
        append_pages(student, appended_page_counts.get(student.pdf_filename, student.pdf_page_count))
    add_submissions(
        exam,
        [build_student(new.filename, sum(end - start + 1 for start, end in new.page_ranges), new.display_name) for new in plan.new_files],
    )
