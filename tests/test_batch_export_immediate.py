from pathlib import Path

import fitz
import numpy
import pytest

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui import ui_intent_controller as uic_module
from korrektor.adapters.gui import ui_intent_controller_batch_export as batch_export_module
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.models import (
    ExamProject,
    PdfAnnotation,
    RegionAssignment,
    RegionBox,
    StudentExam,
    TaskDefinition,
    utc_now_iso,
)
from korrektor.infrastructure.pdf import pdf_document_writer as pdf_writer_module
from korrektor.infrastructure.pdf.mark_stamps import add_mark_stamp


@pytest.fixture(autouse=True)
def _no_real_dialogs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(uic_module.messagebox, "showerror", lambda *args, **kwargs: None)
    monkeypatch.setattr(uic_module.messagebox, "showinfo", lambda *args, **kwargs: None)


class _FakeApp:
    def set_status(self, text: str) -> None:
        pass

    def invalidate_doc_cache(self, pdf_filenames) -> None:
        pass

    def render_overview_rows(self, rows) -> None:
        pass

    def sync_current_exam_from_repository(self) -> None:
        pass

    def refresh_exam_content_in_place(self) -> None:
        pass


def _build_student_pdf(path: Path) -> None:
    document = fitz.open()
    document.new_page(width=200, height=300)
    document.save(path)
    document.close()


def _build_exam(exam_folder: Path, *, student_names: tuple[str, ...] = ("Alice", "Bob")) -> ExamProject:
    now = utc_now_iso()
    students = []
    for name in student_names:
        pdf_filename = f"{name}.pdf"
        _build_student_pdf(exam_folder / pdf_filename)
        students.append(
            StudentExam(student_id=name.lower(), display_name=name, pdf_filename=pdf_filename, pdf_page_count=1)
        )
    return ExamProject(
        exam_id="exam-1",
        exam_name="Mathe",
        folder_path=str(exam_folder),
        created_at=now,
        updated_at=now,
        standard_page_count=1,
        students=students,
        regions=[
            RegionAssignment(
                region_id="r-a",
                student_pdf="",
                page_number=1,
                box=RegionBox(0, 0, 100, 100),
                task_codes=["1A"],
                assigned_area_codes=["A"],
                is_read_complete=True,
            ),
        ],
        tasks=[TaskDefinition(code="1A", name="1A", max_points=10.0)],
        school_class="10a",
        subject="Mathematik",
    )


def _setup(tmp_path: Path, **exam_kwargs) -> tuple[UiIntentController, ExamProject, Path]:
    exam_folder = tmp_path / "exam"
    exam_folder.mkdir()
    deps = build_gui_dependencies(tmp_path / "repo")
    controller = UiIntentController(app=_FakeApp(), deps=deps)
    exam = _build_exam(exam_folder, **exam_kwargs)
    controller._deps.exam_repository.save_exam(exam)
    return controller, exam, exam_folder


def _page_count(pdf_path: Path) -> int:
    document = fitz.open(pdf_path)
    try:
        return document.page_count
    finally:
        document.close()


def _annotation_count(pdf_path: Path) -> int:
    document = fitz.open(pdf_path)
    try:
        return sum(len(list(page.annots() or [])) for page in document)
    finally:
        document.close()


def _first_page_raster(pdf_path: Path) -> numpy.ndarray:
    document = fitz.open(pdf_path)
    try:
        pix = document.load_page(0).get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        return numpy.frombuffer(pix.samples, dtype=numpy.uint8).reshape(pix.height, pix.width, 3).astype(int)
    finally:
        document.close()


def _default_scores(controller: UiIntentController, exam: ExamProject) -> dict[str, dict[str, float]]:
    for student in exam.students:
        controller._deps.score_repository.save_score(
            exam=exam, student_id=student.student_id, task_code="1A", points=8.0, max_points=10.0
        )
    return controller._deps.score_repository.load_scores(exam=exam)


_ALL_SECTIONS = frozenset({"summary", "tasks", "categories", "chart"})


def test_export_batch_succeeds_from_scratch(tmp_path: Path) -> None:
    controller, exam, folder = _setup(tmp_path)
    scores = _default_scores(controller, exam)
    output_dir = tmp_path / "export"

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice", "bob"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="{Name}_{Klasse}_{Fach}_{Nr}",
    )

    assert result is not None
    exported, failed = result
    assert set(exported) == {"Alice", "Bob"}
    assert failed == []
    alice_path = output_dir / "Alice_10a_Mathematik_01.pdf"
    bob_path = output_dir / "Bob_10a_Mathematik_02.pdf"
    assert alice_path.exists()
    assert bob_path.exists()
    assert _page_count(alice_path) == 2
    assert _annotation_count(alice_path) == 0  # flattened, the stats marker is gone too
    # source PDFs must stay untouched by the export
    assert _page_count(folder / "Alice.pdf") == 1


def _export_without_sections(controller, exam, scores, output_dir: Path, student_ids=("alice",)):
    return controller.export_students_batch(
        exam=exam,
        student_ids=list(student_ids),
        scores=scores,
        sections=frozenset(),
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="{Name}_{Klasse}",
    )


def test_export_batch_without_sections_copies_and_renames_only(tmp_path: Path) -> None:
    controller, exam, folder = _setup(tmp_path)
    scores = _default_scores(controller, exam)
    output_dir = tmp_path / "export"

    result = _export_without_sections(controller, exam, scores, output_dir, student_ids=("alice", "bob"))

    assert result == (["Alice", "Bob"], [])
    destination = output_dir / "Alice_10a.pdf"
    assert _page_count(destination) == 1
    assert pdf_writer_module.read_trailing_page_marker(destination) is None
    assert (output_dir / "Bob_10a.pdf").exists()
    assert _page_count(folder / "Alice.pdf") == 1


@pytest.mark.parametrize("sections", [frozenset(), _ALL_SECTIONS], ids=["copy_only", "with_stats_page"])
@pytest.mark.parametrize("page_rotation", [0, 90])
def test_export_batch_flattens_marks_into_the_copy_only(tmp_path: Path, sections, page_rotation) -> None:
    """The mark looks the same in the copy but is page content there; the working PDF keeps its annotation."""
    controller, exam, folder = _setup(tmp_path, student_names=("Alice",))
    scores = _default_scores(controller, exam)
    source_path = folder / "Alice.pdf"

    def _add_mark(document: fitz.Document) -> None:
        page = document.load_page(0)
        page.set_rotation(page_rotation)
        mark = PdfAnnotation(
            annotation_id="m1", student_pdf="Alice.pdf", page_number=1, annotation_type="symbol", content="✓",
            color_hex="#d62828", x=100.0, y=100.0, font_size=20.0,
        )
        add_mark_stamp(page, mark)

    pdf_writer_module.rewrite_pdf_atomically(source_path, _add_mark)
    output_dir = tmp_path / "export"

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice"],
        scores=scores,
        sections=sections,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="{Name}",
    )

    assert result == (["Alice"], [])
    destination = output_dir / "Alice.pdf"
    assert _annotation_count(destination) == 0
    assert _annotation_count(source_path) == 1
    source_raster = _first_page_raster(source_path)
    assert (source_raster != 255).any()  # the comparison below really covers a visible mark
    assert numpy.abs(source_raster - _first_page_raster(destination)).max() <= 8


def test_export_batch_without_sections_drops_existing_stats_page_in_copy_only(tmp_path: Path) -> None:
    controller, exam, folder = _setup(tmp_path, student_names=("Alice",))
    scores = _default_scores(controller, exam)
    source_path = folder / "Alice.pdf"
    pdf_writer_module.append_marked_stats_page(source_path, _one_page_pdf_bytes(), replace_existing=False)
    exam.students[0].stats_report_appended = True
    controller._deps.exam_repository.save_exam(exam)
    output_dir = tmp_path / "export"

    result = _export_without_sections(controller, exam, scores, output_dir)

    assert result == (["Alice"], [])
    destination = output_dir / "Alice_10a.pdf"
    assert _page_count(destination) == 1
    assert pdf_writer_module.read_trailing_page_marker(destination) is None
    assert _page_count(source_path) == 2  # source keeps its Statistikseite


def test_export_batch_without_sections_needs_no_evaluation(tmp_path: Path, monkeypatch) -> None:
    controller, exam, _folder = _setup(tmp_path, student_names=("Alice",))
    monkeypatch.setattr(controller, "compute_student_result_for_exam", lambda **_kwargs: None)
    output_dir = tmp_path / "export"

    result = _export_without_sections(controller, exam, {}, output_dir)

    assert result == (["Alice"], [])
    assert (output_dir / "Alice_10a.pdf").exists()


def test_export_batch_sanitizes_unsafe_display_name_into_folder_name(tmp_path: Path) -> None:
    controller, exam, _folder = _setup(tmp_path, student_names=("Anna",))
    exam.students[0].display_name = "Müller / Anna"
    controller._deps.exam_repository.save_exam(exam)
    scores = _default_scores(controller, exam)
    output_dir = tmp_path / "export"

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["anna"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=True,
        filename_template="{Name}",
    )

    assert result is not None
    exported, failed = result
    assert failed == []
    assert exported == ["Müller / Anna"]
    created_dirs = [entry.name for entry in output_dir.iterdir() if entry.is_dir()]
    assert len(created_dirs) == 1
    assert "/" not in created_dirs[0]


def test_export_batch_aborts_entirely_on_existing_destination_file(tmp_path: Path) -> None:
    controller, exam, _folder = _setup(tmp_path)
    scores = _default_scores(controller, exam)
    output_dir = tmp_path / "export"
    output_dir.mkdir()
    (output_dir / "Alice.pdf").write_bytes(b"already here")

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice", "bob"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="{Name}",
    )

    assert result is None
    assert not (output_dir / "Bob.pdf").exists()
    assert (output_dir / "Alice.pdf").read_bytes() == b"already here"


@pytest.mark.parametrize(
    "filename_template",
    ["{Name}", "Bob"],
    ids=["own_working_pdf", "working_pdf_of_unselected_person"],
)
def test_export_batch_refuses_to_overwrite_a_working_pdf(tmp_path: Path, monkeypatch, filename_template: str) -> None:
    controller, exam, folder = _setup(tmp_path)
    scores = _default_scores(controller, exam)
    before = {name: (folder / name).read_bytes() for name in ("Alice.pdf", "Bob.pdf")}
    errors: list[str] = []
    monkeypatch.setattr(batch_export_module.messagebox, "showerror", lambda _title, text: errors.append(text))

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=folder,
        per_student_folders=False,
        filename_template=filename_template,
    )

    assert result is None
    assert len(errors) == 1 and "keine Klausur-PDF" in errors[0]
    assert {name: (folder / name).read_bytes() for name in before} == before


def test_export_batch_into_exam_folder_under_a_new_name_is_allowed(tmp_path: Path) -> None:
    controller, exam, folder = _setup(tmp_path, student_names=("Alice",))
    scores = _default_scores(controller, exam)
    before = (folder / "Alice.pdf").read_bytes()

    result = _export_without_sections(controller, exam, scores, folder)

    assert result == (["Alice"], [])
    assert (folder / "Alice_10a.pdf").exists()
    assert (folder / "Alice.pdf").read_bytes() == before


def test_export_batch_aborts_entirely_on_within_batch_collision(tmp_path: Path) -> None:
    controller, exam, _folder = _setup(tmp_path)
    scores = _default_scores(controller, exam)
    output_dir = tmp_path / "export"

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice", "bob"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="Abgabe",  # no placeholder distinguishing the two students
    )

    assert result is None
    assert not output_dir.exists() or list(output_dir.iterdir()) == []


def test_export_batch_mid_write_failure_leaves_source_untouched_and_no_broken_file(tmp_path: Path, monkeypatch) -> None:
    controller, exam, folder = _setup(tmp_path)
    scores = _default_scores(controller, exam)
    output_dir = tmp_path / "export"
    source_bytes_before = (folder / "Bob.pdf").read_bytes()

    real_write = pdf_writer_module.write_pdf_copy_atomically
    call_count = {"n": 0}

    def _flaky_write(source_path, destination_path, mutate=None):
        call_count["n"] += 1
        if call_count["n"] == 2:
            raise RuntimeError("simulated failure")
        return real_write(source_path, destination_path, mutate=mutate)

    monkeypatch.setattr(batch_export_module, "write_pdf_copy_atomically", _flaky_write)

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice", "bob"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="{Name}",
    )

    assert result is not None
    exported, failed = result
    assert exported == ["Alice"]
    assert len(failed) == 1
    assert "Bob" in failed[0]
    assert not (output_dir / "Bob.pdf").exists()
    assert not [path for path in output_dir.iterdir() if ".tmp" in path.name]
    assert (folder / "Bob.pdf").read_bytes() == source_bytes_before


def test_export_batch_replaces_existing_marked_stats_page_instead_of_duplicating(tmp_path: Path) -> None:
    controller, exam, folder = _setup(tmp_path, student_names=("Alice",))
    scores = _default_scores(controller, exam)
    source_path = folder / "Alice.pdf"
    pdf_writer_module.append_marked_stats_page(source_path, _one_page_pdf_bytes(), replace_existing=False)
    exam.students[0].stats_report_appended = True
    controller._deps.exam_repository.save_exam(exam)
    assert _page_count(source_path) == 2
    output_dir = tmp_path / "export"

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="{Name}",
    )

    assert result is not None
    exported, failed = result
    assert exported == ["Alice"]
    assert failed == []
    destination = output_dir / "Alice.pdf"
    assert _page_count(destination) == 2  # replaced, not accumulated
    assert _annotation_count(destination) == 0


def test_export_batch_flags_inconsistent_state_as_per_student_failure_not_whole_batch(tmp_path: Path) -> None:
    controller, exam, folder = _setup(tmp_path)
    scores = _default_scores(controller, exam)
    alice = next(s for s in exam.students if s.student_id == "alice")
    alice.stats_report_appended = True  # no marker was ever actually written to Alice.pdf
    controller._deps.exam_repository.save_exam(exam)
    output_dir = tmp_path / "export"

    result = controller.export_students_batch(
        exam=exam,
        student_ids=["alice", "bob"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template="{Name}",
    )

    assert result is not None
    exported, failed = result
    assert exported == ["Bob"]
    assert len(failed) == 1
    assert "Alice" in failed[0]
    assert not (output_dir / "Alice.pdf").exists()
    assert _page_count(folder / "Alice.pdf") == 1  # source untouched


def _one_page_pdf_bytes(text: str = "stats") -> bytes:
    document = fitz.open()
    page = document.new_page(width=200, height=300)
    page.insert_text((20, 20), text)
    data = document.tobytes()
    document.close()
    return data


def _capture_errors(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Collect the texts of error messages (the autouse fixture only silences them)."""
    errors: list[str] = []
    monkeypatch.setattr(uic_module.messagebox, "showerror", lambda title, text, **kwargs: errors.append(text))
    return errors


def _export(controller, exam, scores, output_dir: Path, template: str):
    return controller.export_students_batch(
        exam=exam,
        student_ids=["alice", "bob"],
        scores=scores,
        sections=_ALL_SECTIONS,
        chart_type="Spinnennetz",
        chart_scope="Pro Aufgabe",
        output_dir=output_dir,
        per_student_folders=False,
        filename_template=template,
    )


def test_same_file_name_for_two_people_names_both_people(tmp_path: Path, monkeypatch) -> None:
    """The export service rejects the batch; Korrektor's message still names the file and both people."""
    controller, exam, _folder = _setup(tmp_path)
    errors = _capture_errors(monkeypatch)

    assert _export(controller, exam, _default_scores(controller, exam), tmp_path / "export", "Abgabe") is None
    assert len(errors) == 1
    assert errors[0].startswith("Namensschema ergibt für mehrere Personen denselben Dateinamen:")
    assert "Abgabe.pdf (Alice und Bob)" in errors[0]


def test_existing_destination_message_names_the_file(tmp_path: Path, monkeypatch) -> None:
    controller, exam, _folder = _setup(tmp_path)
    output_dir = tmp_path / "export"
    output_dir.mkdir()
    (output_dir / "Alice.pdf").write_bytes(b"already here")
    errors = _capture_errors(monkeypatch)

    assert _export(controller, exam, _default_scores(controller, exam), output_dir, "{Name}") is None
    assert errors == [f"Diese Datei(en) existieren bereits im Zielordner: {output_dir / 'Alice.pdf'}"]


def test_successful_batch_opens_the_target_folder(tmp_path: Path, recorded_opener) -> None:
    """Setting "PDFs nach dem Export automatisch öffnen" (default on): the service opens the folder once."""
    controller, exam, _folder = _setup(tmp_path)
    output_dir = tmp_path / "export"

    exported, failed = _export(controller, exam, _default_scores(controller, exam), output_dir, "{Name}")
    assert (exported, failed) == (["Alice", "Bob"], [])
    assert recorded_opener.calls == [("open_folder", output_dir)]
