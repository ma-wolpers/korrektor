"""Menü "Sammel-PDF in diese Klausur aufteilen…": Nachscans and new submissions through the real window (synthetic data only)."""

import pytest
from bw_gui.files import FileLockedError
from import_split_tk_support import dialogs, window  # noqa: F401 - fixtures
from tk_test_support import build_pdf, pdf_texts, settle

from korrektor.adapters.gui import ui_intent_controller_submissions as submissions_module
from korrektor.core.domain.models import ExamProject, PdfAnnotation, StudentExam, utc_now_iso


@pytest.fixture
def exam_folder(window, dialogs, tmp_path):  # noqa: F811
    """Open exam with Anna (2 pages, one mark) and Ben (1 page); the Sammel-PDF has 4 pages."""
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "Anna.pdf", 2, "A")
    build_pdf(folder / "Ben.pdf", 1, "B")
    now = utc_now_iso()
    repo = window.deps.exam_repository
    exam_file = repo.save_exam(ExamProject(
        exam_id="nachscan", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=1,
        students=[
            StudentExam(student_id="anna", display_name="Anna", pdf_filename="Anna.pdf", pdf_page_count=2),
            StudentExam(student_id="ben", display_name="Ben", pdf_filename="Ben.pdf", pdf_page_count=1),
        ],
        pdf_annotations=[PdfAnnotation("m1", "Anna.pdf", 2, "symbol", "✓", "#ff0000", 50.0, 60.0)],
    ))
    window.open_exam_detail(repo.load_exam(exam_file), exam_file)
    dialogs.files = (str(build_pdf(tmp_path / "nach.pdf", 4, "N")),)
    yield folder
    if window._scan_session is not None:
        window._scan_session.discard()
    window._return_to_overview()
    window.update()


def _split(window, names):  # noqa: F811
    """Open the wizard from the menu; name the sections ``{start page: name}``."""
    window._menu_split_into_exam()
    session, view = window._import_split_session, window._import_split_view
    for start, name in names.items():
        session.mark_boundary(start)
        session.go_to_page(start)
        window._refresh_import_split_view(page_changed=True)
        view.name_entry.insert(0, name)
    window.update()
    return session, view


def _pages(window):  # noqa: F811
    return {student.display_name: student.pdf_page_count for student in window._current_exam.students}


def test_nachscan_is_appended_new_person_added_and_the_werkstatt_opens(window, dialogs, exam_folder):  # noqa: F811
    session, view = _split(window, {1: "anna", 3: "Cem", 4: ""})
    assert view.popup.title() == "In „Mathe“ aufteilen"
    statuses = [view.section_tree.item(iid)["values"][3] for iid in view.section_tree.get_children()]
    assert statuses == ["angehängt", "", "verworfen"]
    session.go_to_page(1)
    window._refresh_import_split_view(page_changed=True)
    assert "Anna ist schon in der Klausur" in view.hint_var.get()

    dialogs.yesno_answers = [True]
    window._run_import_split()
    settle(window)

    assert len(dialogs.questions) == 1 and not dialogs.errors  # one question names everything
    question = dialogs.questions[0][1]
    assert "• Anna: Seiten 1-2" in question and "• Cem: Seite 3" in question and "verworfen (1):\n• Seite 4" in question
    assert pdf_texts(exam_folder / "Anna.pdf") == ["A 1", "A 2", "N 1", "N 2"] and pdf_texts(exam_folder / "Cem.pdf") == ["N 3"]
    assert _pages(window) == {"Anna": 4, "Ben": 1, "Cem": 1}
    assert window._current_exam.pdf_annotations[0].page_number == 2
    assert window._import_split_session is None and window._active_view == "scan_workshop"
    assert (window._scan_session.current_pdf, window._scan_session.position) == ("Anna.pdf", 3)
    assert "angehängt" in window._status_var.get() and not list(exam_folder.glob("*.tmp.pdf"))

    assert not window._controller.undo()  # not from within the Werkstatt: it would close it
    window._leave_scan_workshop()
    dialogs.yesno_answers = [True, True]
    assert window._controller.undo()
    assert pdf_texts(exam_folder / "Anna.pdf") == ["A 1", "A 2"] and _pages(window) == {"Anna": 2, "Ben": 1}
    assert window._controller.redo()
    assert len(pdf_texts(exam_folder / "Anna.pdf")) == 4 and _pages(window) == {"Anna": 4, "Ben": 1, "Cem": 1}


def test_only_new_persons_need_no_backup_and_open_the_werkstatt_there(window, dialogs, exam_folder):  # noqa: F811
    _split(window, {1: "Cem"})
    dialogs.yesno_answers = [True]
    window._run_import_split()
    assert _pages(window)["Cem"] == 4 and window._scan_session.current_pdf == "Cem.pdf"
    assert not (exam_folder / ".korrektor_originale").exists() and "korrektor_originale" not in dialogs.questions[0][1]


@pytest.mark.parametrize("answer", [False, True])
def test_no_or_a_failure_changes_nothing_and_keeps_the_wizard(window, dialogs, exam_folder, monkeypatch, answer):  # noqa: F811
    session, _view = _split(window, {1: "Cem", 3: "Anna"})
    undo_label = window._controller.undo_label()  # the window (and its history) is shared by all tests
    before = {path.name: path.read_bytes() for path in exam_folder.iterdir() if path.is_file()}

    def _locked(*_args, **_kwargs):
        raise FileLockedError("gesperrt", path=exam_folder / "Anna.pdf")

    if answer:
        monkeypatch.setattr(submissions_module, "append_ranges", _locked)  # after Cem.pdf was written
    dialogs.yesno_answers = [answer]
    window._run_import_split()

    assert {path.name: path.read_bytes() for path in exam_folder.iterdir() if path.is_file()} == before
    assert window._import_split_session is session and len(dialogs.errors) == int(answer)
    assert _pages(window) == {"Anna": 2, "Ben": 1} and window._controller.undo_label() == undo_label


def test_saving_fails_after_the_swap_and_everything_is_rolled_back(window, dialogs, exam_folder, monkeypatch):  # noqa: F811
    session, _view = _split(window, {1: "Cem", 3: "Anna"})
    monkeypatch.setattr(window.deps.exam_repository, "save_exam", lambda _exam: (_ for _ in ()).throw(OSError("voll")))
    dialogs.yesno_answers = [True]
    window._run_import_split()
    assert pdf_texts(exam_folder / "Anna.pdf") == ["A 1", "A 2"] and not (exam_folder / "Cem.pdf").exists()
    assert window._import_split_session is session and "voll" in dialogs.errors[0][1]
    assert _pages(window) == {"Anna": 2, "Ben": 1} and not list(exam_folder.glob("*.tmp.pdf"))


def test_problems_and_open_werkstatt_changes_are_refused_before_writing(window, dialogs, exam_folder):  # noqa: F811
    session, _view = _split(window, {1: "Anna", 3: "Anna?"})
    window._run_import_split()
    assert "meinen beide Anna" in dialogs.errors[0][1] and window._import_split_session is session

    window._start_scan_workshop()
    window._scan_rotate_key(1)
    window._run_import_split()
    assert "Scan-Werkstatt" in dialogs.infos[-1][1] and not dialogs.questions
