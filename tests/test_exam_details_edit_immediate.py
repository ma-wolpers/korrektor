"""'Klausurdaten bearbeiten': name/Klasse/Fach and folder rename, each one undo step (fake app, synthetic PDFs)."""

from pathlib import Path

import fitz
import pytest
from form_dialog_fake import FakeForm

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.blattwerk_link_reader import BlattwerkLinkReader
from korrektor.adapters.gui.exam_details_form import FOLDER_EXISTS_TEXT, ask_exam_details_with_folder, folder_name_problem
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.infrastructure.blattwerk.blattwerk_bridge import BlattwerkBridge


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

    details, folder_name = ask_exam_details_with_folder("Klausurdaten bearbeiten", ExamDetails("Mathe"), folder, BlattwerkLinkReader(BlattwerkBridge(tmp_path)))

    assert seen["keys"] == ["name", "school_class", "subject", "blattwerk", "folder"]
    assert seen["taken"] == ("folder", FOLDER_EXISTS_TEXT) and seen["case_only"] is None
    assert details == ExamDetails("Mathe 10a") and folder_name == "Mathe 10a"
