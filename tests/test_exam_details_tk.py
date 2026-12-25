"""Real-Tk: 'Klausurdaten bearbeiten' renames the folder of the open exam (PDFs open) and undo brings it back."""

from __future__ import annotations

from form_dialog_fake import FakeForm
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.models import ExamProject, StudentExam, utc_now_iso


def test_rename_folder_of_the_open_exam_and_undo_keeps_it_open(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    old, new = tmp_path / "Bio alt", tmp_path / "Bio 10b"
    old.mkdir()
    build_pdf(old / "Anna.pdf", 2, "A")
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-details-tk",
        exam_name="Bio",
        folder_path=str(old),
        created_at=now,
        updated_at=now,
        standard_page_count=2,
        students=[StudentExam(student_id="anna", display_name="Anna", pdf_filename="Anna.pdf", pdf_page_count=2)],
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    form = FakeForm()
    form.answers = [[{"name": "Bio 10b", "school_class": "10b", "subject": "Bio", "folder": "Bio 10b"}]]
    monkeypatch.setattr(dialog_services.formdialog, "askform", form)
    try:
        window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
        window._start_reading_mode()  # renders a page: the PDF is now open in the document cache
        settle(window, 150)
        assert window._pdf_documents.cached_filenames()

        window._menu_edit_exam_details()
        settle(window)

        assert not old.exists() and (new / "Anna.pdf").exists()
        assert window._current_exam.folder_path == str(new.resolve())
        assert window._detail_name.get() == "Name: Bio 10b · Klasse: 10b · Fach: Bio"

        window._controller.undo()
        settle(window)

        assert old.exists() and not new.exists()
        assert window._current_exam is not None and window._current_exam.folder_path == str(old.resolve())
        assert window._detail_name.get() == "Name: Bio"
    finally:
        window._return_to_overview()
        window.update()
