"""'Klausurdaten bearbeiten': name/Klasse/Fach and folder rename, each one undo step (fake app, synthetic PDFs)."""

from pathlib import Path

import fitz
import pytest
from form_dialog_fake import FakeForm
from stammbuch.course_key import CourseKey

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.catalog_link_reader import CatalogLinkReader
from korrektor.adapters.gui.exam_details_form import (
    FOLDER_EXISTS_TEXT,
    ask_exam_details_with_folder,
    details_from_values,
    exam_detail_fields,
    folder_name_problem,
)
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.core.domain.grading_catalog import CatalogLink
from tests.catalog_fixtures import catalog_data
from tests.fake_catalog_source import FakeCatalogSource


class _FakeApp:
    """Records what the controller asks the main window to do."""

    def __init__(self) -> None:
        self.statuses: list[str] = []
        self.released = 0
        self.synced = 0

    def set_status(self, text: str) -> None:
        self.statuses.append(text)

    def render_overview_rows(self, rows) -> None:
        pass

    def release_exam_files(self) -> None:
        self.released += 1

    def sync_current_exam_from_repository(self) -> None:
        self.synced += 1

    def refresh_exam_content_in_place(self) -> None:
        pass


@pytest.fixture
def errors(monkeypatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **kw: seen.append(text))
    return seen


def _setup(tmp_path: Path):
    folder = tmp_path / "Mathe alt"
    folder.mkdir()
    document = fitz.open()
    document.new_page()
    document.save(folder / "Anna.pdf")
    document.close()
    app = _FakeApp()
    controller = UiIntentController(app=app, deps=build_gui_dependencies(tmp_path / "base"))
    result = controller._deps.create_exam_usecase.execute(folder_path=folder, exam_name="Mathe", school_class="", subject="")
    return controller, app, result.exam


def _registered_folder(controller, exam_id: str) -> Path:
    return controller._deps.exam_repository.registry.folder_for(exam_id)


def test_name_class_subject_change_is_one_content_step(tmp_path, errors):
    controller, app, exam = _setup(tmp_path)

    updated = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails(" Mathe 10a ", "10a", "Mathe"), folder_name="Mathe alt"
    )

    assert ExamDetails.of(updated) == ExamDetails("Mathe 10a", "10a", "Mathe")
    assert app.released == 0 and controller.undo_label() == "Klausurdaten geändert: Mathe 10a"
    assert controller.undo()
    reloaded = controller._deps.exam_repository.load_exam(Path(exam.folder_path) / "korrektor_klausur.json")
    assert ExamDetails.of(reloaded) == ExamDetails("Mathe")


def test_a_course_replaces_class_and_subject_and_one_undo_brings_them_back(tmp_path, errors):
    controller, _app, exam = _setup(tmp_path)
    typed = controller.edit_exam_details_immediate(exam=exam, details=ExamDetails("Mathe", "10a", "Mathe"), folder_name="Mathe alt")
    assert (typed.class_label, typed.subject_label) == ("10a", "Mathe")

    course = CourseKey.parse("Mat gr6 26-2")
    updated = controller.edit_exam_details_immediate(
        exam=typed, details=ExamDetails("Mathe", "10a", "Mathe", course=course, is_final_exam=True), folder_name="Mathe alt"
    )

    assert (updated.course, updated.is_final_exam) == (course, True)
    assert (updated.school_class, updated.subject) == ("", ""), "sonst gäbe es zwei Antworten auf dieselbe Frage"
    assert (updated.class_label, updated.subject_label) == ("gr6", "Mathematik")
    assert controller.undo()
    assert ExamDetails.of(controller._deps.exam_repository.load_exam(Path(exam.folder_path) / "korrektor_klausur.json")) == ExamDetails("Mathe", "10a", "Mathe")


def test_the_form_reads_course_and_kind_and_rejects_half_a_course(tmp_path):
    reader = CatalogLinkReader(FakeCatalogSource())
    fields = {field.key: field for field in exam_detail_fields(ExamDetails("Mathe", course=CourseKey.parse("Mat gr6 26-2")), reader)}

    assert fields["course"].initial == "Mat gr6 26-2" and fields["kind"].initial == "regular"
    assert fields["course"].validate("") is None and fields["course"].validate(" Inf ma1 27-1 ") is None
    assert "26-2" in fields["course"].validate("Mat gr6")

    values = {key: field.initial for key, field in fields.items()} | {"course": " Inf ma1 27-1 ", "kind": "final", "subject": "alt"}
    assert details_from_values(values) == ExamDetails("Mathe", course=CourseKey.parse("Inf ma1 27-1"), is_final_exam=True)


def test_without_a_source_the_form_has_no_blattwerk_field_and_keeps_the_link():
    """Korrektor on its own (no `CatalogSource`): no field, and editing the details never drops a stored catalog."""
    kept = CatalogLink("C:/weg/probe.kbw", "t", catalog_data())
    reader = CatalogLinkReader(None, keep=kept)
    details = ExamDetails("Mathe", catalog_path=kept.source)
    fields = {field.key: field for field in exam_detail_fields(details, reader)}

    assert not reader.can_link and "blattwerk" not in fields
    values = {key: field.initial for key, field in fields.items()}
    assert details_from_values(values, catalog_path=details.catalog_path) == details
    assert reader.link_for(details.catalog_path) is kept
    assert details_from_values(values).catalog_path == ""  # a new exam without the field has no link


def test_unchanged_details_save_nothing(tmp_path, errors):
    controller, app, exam = _setup(tmp_path)

    assert controller.edit_exam_details_immediate(exam=exam, details=ExamDetails("Mathe"), folder_name="Mathe alt") is None
    assert not controller.can_undo() and app.statuses[-1] == "Klausurdaten unverändert"


def test_folder_rename_moves_everything_and_undo_redo_replays_it(tmp_path, errors):
    controller, app, exam = _setup(tmp_path)
    old, new = tmp_path / "Mathe alt", tmp_path / "Mathe 10a"

    updated = controller.edit_exam_details_immediate(exam=exam, details=ExamDetails("Mathe 10a", "10a"), folder_name="Mathe 10a")

    assert updated.folder_path == str(new.resolve()) and updated.school_class == "10a"
    assert not old.exists() and (new / "Anna.pdf").exists() and (new / "korrektor_klausur.json").exists()
    assert _registered_folder(controller, exam.exam_id) == new.resolve()
    assert app.released == 1 and app.synced == 1

    assert controller.undo()
    assert old.exists() and not new.exists() and _registered_folder(controller, exam.exam_id) == old.resolve()
    assert ExamDetails.of(controller._deps.exam_repository.load_exam(old / "korrektor_klausur.json")) == ExamDetails("Mathe")
    assert app.released == 2

    assert controller.redo()
    assert new.exists() and not old.exists()
    assert controller._deps.exam_repository.load_exam(new / "korrektor_klausur.json").school_class == "10a"


def test_folder_rename_onto_an_existing_folder_is_refused(tmp_path, errors):
    controller, _app, exam = _setup(tmp_path)
    (tmp_path / "belegt").mkdir()

    assert controller.edit_exam_details_immediate(exam=exam, details=ExamDetails("Mathe"), folder_name="belegt") is None
    assert "belegt" in errors[-1] and (tmp_path / "Mathe alt" / "korrektor_klausur.json").exists()
    assert not controller.can_undo()


def test_folder_name_check_accepts_only_names_usable_as_typed():
    assert folder_name_problem("Mathe 10a") is None
    assert "möglich wäre „Mathe 10a“" in folder_name_problem("Mathe: 10a")
    assert folder_name_problem("???") == "Dieser Name ergibt keinen gültigen Ordnernamen."


def test_edit_form_asks_everything_at_once_and_rejects_a_taken_folder(tmp_path, monkeypatch):
    folder = tmp_path / "Mathe alt"
    folder.mkdir()
    (tmp_path / "belegt").mkdir()
    seen = {}

    def _askform(title, sections, *, validate=None, **kwargs):
        seen["keys"] = [field.key for field in sections[0].fields]
        seen["taken"] = validate({"name": "M", "school_class": "", "subject": "", "folder": "belegt"})
        seen["case_only"] = validate({"name": "M", "school_class": "", "subject": "", "folder": "MATHE ALT"})
        return FakeForm.__call__(form, title, sections)

    form = FakeForm()
    form.answers = [[{"name": "Mathe 10a", "folder": " Mathe 10a "}]]
    monkeypatch.setattr(dialog_services.formdialog, "askform", _askform)

    details, folder_name = ask_exam_details_with_folder("Klausurdaten bearbeiten", ExamDetails("Mathe"), folder, CatalogLinkReader(FakeCatalogSource()))

    assert seen["keys"] == ["name", "course", "school_class", "subject", "kind", "blattwerk", "folder"]
    assert seen["taken"] == ("folder", FOLDER_EXISTS_TEXT) and seen["case_only"] is None
    assert details == ExamDetails("Mathe 10a") and folder_name == "Mathe 10a"
