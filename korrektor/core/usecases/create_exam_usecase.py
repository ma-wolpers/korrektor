from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from stammbuch.course_key import CourseKey

from korrektor.core.domain.grading_catalog import CatalogLink
from korrektor.core.domain.models import ExamProject, utc_now_iso
from korrektor.core.domain.submission_roster import build_student, standard_page_count_for
from korrektor.core.ports.repositories import ExamRepository, PdfScanRepository
from korrektor.infrastructure.repositories.file_utils import slugify


@dataclass(slots=True)
class CreateExamResult:
    exam: ExamProject
    exam_file: Path


class CreateExamUseCase:
    def __init__(self, exam_repo: ExamRepository, pdf_scan_repo: PdfScanRepository) -> None:
        self._exam_repo = exam_repo
        self._pdf_scan_repo = pdf_scan_repo

    def execute(
        self,
        *,
        folder_path: Path,
        exam_name: str | None = None,
        school_class: str = "",
        subject: str = "",
        display_name_by_filename: Mapping[str, str] | None = None,
        catalog_link: CatalogLink | None = None,
        course: CourseKey | None = None,
        is_final_exam: bool = False,
    ) -> CreateExamResult:
        """Create and save a new exam from a folder with one PDF per student.

        Args:
            folder_path: Exam folder; every ``*.pdf`` in it becomes one student.
            exam_name: Name of the exam (default: the folder name).
            school_class: Optional class, only used by export filename templates.
            subject: Optional subject, only used by export filename templates.
            display_name_by_filename: Optional ``{pdf_filename: display_name}``
                from the PDF import wizard, so a student shows exactly the
                name typed there ("Anna Müller") although the file follows
                the Namenmodus convention (``Anna_Müller.pdf``). Files without
                an entry keep the previous rule: display name = file stem.
                ``student_id`` is always derived from the file stem, so the
                folder flow behaves exactly as before.
            catalog_link: Optional linked Blattwerk exam (already read and checked,
                `CatalogLinkReader`); a new exam has no tasks, so nothing needs comparing.
            course: Optional course the exam belongs to; replaces class and subject.
            is_final_exam: Whether the exam is kept longer (final examination).

        Raises:
            ValueError: The folder already holds exam data
                (``korrektor_klausur.json`` - never overwritten), or it contains no PDF.
        """
        exam_file = self._exam_repo.exam_file_for_folder(folder_path)
        if self._exam_repo.exam_file_exists(exam_file):
            header = self._exam_repo.read_exam_header(exam_file) or {}
            existing_name = header.get("exam_name") or "(unbekannt)"
            raise ValueError(
                f"In diesem Ordner liegen bereits die Daten der Klausur '{existing_name}'. "
                "Eine neue, leere Klausur würde sie überschreiben - bitte die vorhandene Klausur "
                "übernehmen bzw. über die Übersicht öffnen."
            )
        scan_entries = self._pdf_scan_repo.scan_exam_folder(folder_path)
        if not scan_entries:
            raise ValueError("Im gewählten Ordner wurden keine PDFs gefunden.")

        display_names = display_name_by_filename or {}
        students = [
            build_student(pdf_filename, page_count, display_names.get(pdf_filename, ""))
            for pdf_filename, page_count in scan_entries
        ]
        standard_page_count = standard_page_count_for(students)
        created = utc_now_iso()

        effective_name = exam_name.strip() if exam_name else folder_path.name
        exam = ExamProject(
            exam_id=f"{slugify(effective_name)}-{uuid4().hex[:8]}",
            exam_name=effective_name,
            folder_path=str(folder_path),
            created_at=created,
            updated_at=created,
            standard_page_count=standard_page_count,
            students=students,
            regions=[],
            tasks=[],
            person_task_completions=[],
            is_reading_complete=False,
            school_class=school_class.strip(),
            subject=subject.strip(),
            catalog_link=catalog_link,
            course=course,
            is_final_exam=is_final_exam,
        )
        exam_file = self._exam_repo.save_exam(exam)
        return CreateExamResult(exam=exam, exam_file=exam_file)
