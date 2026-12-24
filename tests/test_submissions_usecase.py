"""Add submissions afterwards / delete unbewertete ones (domain rules + use cases on a tmp folder)."""

from pathlib import Path

import fitz
import pytest

from app.core.domain.model_regions import UnscoredPage
from app.core.domain.model_students import PersonTaskCompletion
from app.core.domain.submission_roster import evaluation_traces, plan_new_submissions, remove_submissions
from app.core.usecases.create_exam_usecase import CreateExamUseCase
from app.core.usecases.submissions_usecase import (
    AddSubmissionsUseCase,
    DeleteSubmissionsUseCase,
    SubmissionConflictError,
    SubmissionEvaluatedError,
    delete_pdfs,
    restore_pdfs,
)
from app.infrastructure.repositories.csv_score_repository import CsvScoreRepository
from app.infrastructure.repositories.json_exam_repository import JsonExamRepository
from app.infrastructure.repositories.pymupdf_scan_repository import PyMuPdfScanRepository


def _pdf(path: Path, pages: int) -> None:
    """Write a synthetic PDF with ``pages`` empty pages."""
    document = fitz.open()
    for _ in range(pages):
        document.new_page()
    document.save(path)
    document.close()


@pytest.fixture
def setup(tmp_path: Path):
    """Exam folder with Alice (3 pages) and Bob (2 pages), created through `CreateExamUseCase`."""
    folder = tmp_path / "exam"
    folder.mkdir()
    _pdf(folder / "Alice.pdf", 3)
    _pdf(folder / "Bob.pdf", 2)
    repo = JsonExamRepository(index_root=tmp_path / "index")
    scan = PyMuPdfScanRepository()
    exam = CreateExamUseCase(exam_repo=repo, pdf_scan_repo=scan).execute(folder_path=folder).exam
    return folder, repo, scan, exam


def test_add_takes_only_new_pdfs_with_wizard_names_and_recomputes_standard_pages(setup) -> None:
    folder, repo, scan, exam = setup
    _pdf(folder / "Cem_Yilmaz.pdf", 1)
    change = AddSubmissionsUseCase(repo, scan).execute(exam, {"Cem_Yilmaz.pdf": "Cem Yılmaz"})
    assert [s.display_name for s in change.students] == ["Cem Yılmaz"]
    assert [s.student_id for s in change.exam.students] == ["alice", "bob", "cem-yilmaz"]
    assert change.exam.standard_page_count == 1
    assert AddSubmissionsUseCase(repo, scan).execute(change.exam) is None


def test_add_refuses_all_on_id_conflict(setup) -> None:
    folder, repo, scan, exam = setup
    _pdf(folder / "ALICE .pdf", 1)
    _pdf(folder / "Dana.pdf", 1)
    with pytest.raises(SubmissionConflictError, match="Alice.pdf"):
        AddSubmissionsUseCase(repo, scan).execute(exam)
    assert len(repo.load_exam(repo.exam_file_for_folder(folder)).students) == 2


def test_conflict_between_two_new_files() -> None:
    from app.core.domain.models import ExamProject

    exam = ExamProject("x", "x", "", "", "", 0)
    plan = plan_new_submissions(exam, [("Anna Müller.pdf", 1), ("Anna_Müller.pdf", 1)])
    assert len(plan.new_students) == 1 and len(plan.conflicts) == 1


def test_traces_name_each_kind_of_evaluation(setup) -> None:
    _folder, _repo, _scan, exam = setup
    assert evaluation_traces(exam, {}, "bob") == []
    assert evaluation_traces(exam, {"bob": {"A1": 2.0}}, "bob") == ["Punkte"]
    exam.person_task_completions.append(PersonTaskCompletion("bob", "A1"))
    exam.task_comments["bob"] = {"A1": "gut"}
    assert evaluation_traces(exam, {}, "bob") == ["Kommentare", "Fertig-Status"]


def test_remove_drops_zuschnitt_data_of_the_pdf(setup) -> None:
    _folder, _repo, _scan, exam = setup
    exam.unscored_pages.append(UnscoredPage("Alice.pdf", 3))
    removed = remove_submissions(exam, ["alice"])
    assert [s.pdf_filename for s in removed] == ["Alice.pdf"]
    assert exam.unscored_pages == [] and exam.standard_page_count == 2


def test_delete_removes_pdf_and_undo_restores_it_byte_identical(setup) -> None:
    folder, repo, _scan, exam = setup
    original = (folder / "Bob.pdf").read_bytes()
    change = DeleteSubmissionsUseCase(repo, CsvScoreRepository()).execute(exam, ["bob"])
    assert not (folder / "Bob.pdf").exists()
    assert [s.student_id for s in change.exam.students] == ["alice"]
    restore_pdfs(change.deleted_pdfs)
    repo.write_exam_payload(repo.exam_file_for_folder(folder), change.before_payload)
    assert (folder / "Bob.pdf").read_bytes() == original
    assert len(repo.load_exam(repo.exam_file_for_folder(folder)).students) == 2
    delete_pdfs(change.deleted_pdfs)
    assert not (folder / "Bob.pdf").exists()


def test_delete_refuses_evaluated_submission_and_changes_nothing(setup) -> None:
    folder, repo, _scan, exam = setup
    exam.task_comments["bob"] = {"A1": "fehlt"}
    with pytest.raises(SubmissionEvaluatedError, match="Kommentare"):
        DeleteSubmissionsUseCase(repo, CsvScoreRepository()).execute(exam, ["alice", "bob"])
    assert (folder / "Alice.pdf").exists() and len(exam.students) == 2
