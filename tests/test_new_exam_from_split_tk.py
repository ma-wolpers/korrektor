"""End-to-end "Neue Klausur" -> "Große PDF(s) aufteilen" through the real window (synthetic data only)."""

from __future__ import annotations

from form_dialog_fake import FakeForm
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui import ui_intent_controller_overview as overview_module


def test_new_exam_from_split_creates_exam_with_typed_names_and_opens_it(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    source = build_pdf(tmp_path / "sammel.pdf", 4, "S")
    form = FakeForm()
    form.answers = [[{"name": "Mathe 10a", "school_class": "10a", "subject": "Mathe"}]]
    monkeypatch.setattr(overview_module.choicedialog, "askchoice", lambda *args, **kwargs: "split")
    monkeypatch.setattr(dialog_services.filedialog, "askopenfilenames", lambda **kwargs: (str(source),))
    monkeypatch.setattr(dialog_services.filedialog, "askdirectory", lambda **kwargs: str(tmp_path / "abgaben"))
    monkeypatch.setattr(dialog_services.formdialog, "askform", form)
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *args, **kwargs: None)
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda t, m, **kw: (_ for _ in ()).throw(AssertionError(m)))
    try:
        window._controller.create_exam()
        session = window._import_split_session
        view = window._import_split_view
        assert session is not None and session.creates_exam
        assert view.popup.title() == "Neue Klausur: PDF aufteilen"
        view.name_entry.insert(0, "Anna Müller")
        session.mark_boundary(3)
        session.go_to_page(3)
        window._refresh_import_split_view(page_changed=True)
        view.name_entry.insert(0, "Ben")
        settle(window)
        document = session.document

        window._run_import_split()
        settle(window)

        assert window._import_split_session is None and document.is_closed
        exam = window._current_exam
        assert exam is not None and exam.exam_name == "Mathe 10a"
        assert sorted(student.display_name for student in exam.students) == ["Anna Müller", "Ben"]
        assert sorted(student.pdf_filename for student in exam.students) == ["Anna_Müller.pdf", "Ben.pdf"]
        assert window._active_view == "scan_workshop" and window._reading_active is False
    finally:
        window._end_import_split_session()
        window._return_to_overview()
        window.update()


def test_new_exam_from_split_with_two_klausuren_creates_both_and_opens_the_first(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    source = build_pdf(tmp_path / "sammel.pdf", 4, "S")
    answers = ["Bio 10b"]  # the wizard's name prompt for the new Klausur
    form = FakeForm()
    form.answers = [[{"name": "Bio 10a", "school_class": "10a", "subject": "Bio"}, {"school_class": "10b", "subject": "Bio"}]]
    titles: list[str] = []

    def _ask(title, prompt, **kwargs):
        titles.append(title)
        return answers.pop(0)

    monkeypatch.setattr(overview_module.choicedialog, "askchoice", lambda *args, **kwargs: "split")
    monkeypatch.setattr(dialog_services.filedialog, "askopenfilenames", lambda **kwargs: (str(source),))
    monkeypatch.setattr(dialog_services.filedialog, "askdirectory", lambda **kwargs: str(tmp_path / "abgaben"))
    monkeypatch.setattr(dialog_services.simpledialog, "askstring", _ask)
    monkeypatch.setattr(dialog_services.formdialog, "askform", form)
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *args, **kwargs: None)
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda t, m, **kw: (_ for _ in ()).throw(AssertionError(m)))
    try:
        window._controller.create_exam()
        session = window._import_split_session
        view = window._import_split_view
        view.name_entry.insert(0, "Anna")
        session.mark_boundary(3)
        session.go_to_page(3)
        window._refresh_import_split_view(page_changed=True)
        view.name_entry.insert(0, "Ben")
        window._choose_import_split_group(1)
        settle(window)

        window._run_import_split()
        settle(window)

        assert window._import_split_session is None
        assert len(titles) == 1 and len(form.calls) == 1  # all exams in one form, no prompt chain
        sections = form.calls[0][1]
        assert [section.title for section in sections] == ["Klausur 1", "Bio 10b"]
        exam = window._current_exam
        assert exam is not None and exam.exam_name == "Bio 10a"
        assert [student.display_name for student in exam.students] == ["Anna"]
        assert (tmp_path / "abgaben" / "Bio 10b" / "korrektor_klausur.json").exists()
        assert window._active_view == "scan_workshop" and window._reading_active is False
    finally:
        window._end_import_split_session()
        window._return_to_overview()
        window.update()
