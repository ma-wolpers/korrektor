"""Layout of the printed exam with a link: copied into the exam folder by content, one undo step, a notice when missing.

Synthetic only: the "printed PDF" is a few bytes (the Korrektor only copies and names
it here), the source is `FakeCatalogSource` with a layout in `print_layout` format.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.catalog_link_reader import read_link
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.core.domain.print_layout import STATUS_MISSING, STATUS_OUTDATED, PrintLayout
from tests.catalog_fixtures import catalog_data
from tests.fake_catalog_source import FakeCatalogSource, with_source
from tests.test_exam_details_edit_immediate import _setup


def _layout(pdf: Path) -> dict:
    return {
        "status": "ok", "message": "", "pages": [{"width": 595.3, "height": 841.9}],
        "regions": [{"code": "1A", "page": 1, "box": [56.7, 100.0, 538.6, 300.0]}], "answer_fields": [], "template_pdf": str(pdf),
    }


@pytest.fixture
def linked(tmp_path: Path, monkeypatch):
    """An exam linked to a `.kbw` whose printed PDF says ``%PDF eins``; no dialog may open on the way."""
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda *a, **k: pytest.fail("no notice for a fine layout"))
    controller, _app, exam = _setup(tmp_path)
    pdf = tmp_path / "blattwerk" / "Probe.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(b"%PDF eins")
    kbw = tmp_path / "blattwerk" / "Probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    source = with_source(controller, FakeCatalogSource(lambda path: catalog_data()))
    source.layouts = {"task": _layout(pdf)}
    updated = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", catalog_path=str(kbw)), folder_name="Mathe alt", catalog_link=read_link(str(kbw), source)
    )
    return controller, updated, pdf


def _saved(controller, exam):
    return controller._deps.exam_repository.load_exam(Path(exam.folder_path) / "korrektor_klausur.json")


def test_linking_copies_the_printed_exam_and_stores_its_name_and_regions(linked):
    controller, exam, pdf = linked
    layout = exam.catalog_link.layout
    assert layout.is_usable and layout.template.startswith(".korrektor_vorlage/") and layout.template.endswith("/vorlage.pdf")
    assert (Path(exam.folder_path) / layout.template).read_bytes() == b"%PDF eins"
    stored = _saved(controller, exam).catalog_link
    assert stored.layout == layout and stored.template_sources == {}
    assert [(region.code, region.page) for region in stored.layout.regions] == [("1A", 1)]
    assert str(pdf) not in str(stored.to_dict())  # never the source's own path


def test_a_new_export_is_a_new_copy_and_undo_returns_to_the_old_one(linked):
    controller, exam, pdf = linked
    first = exam.catalog_link.layout.template
    assert controller.reload_blattwerk_immediate(exam=exam) is None  # same PDF: unchanged, nothing copied
    pdf.write_bytes(b"%PDF zwei")
    reloaded = controller.reload_blattwerk_immediate(exam=exam)  # only the layout differs: taken without a question
    second = reloaded.catalog_link.layout.template
    folder = Path(exam.folder_path)
    assert second != first and (folder / second).read_bytes() == b"%PDF zwei" and (folder / first).is_file()
    controller.undo()
    assert _saved(controller, exam).catalog_link.layout.template == first


def test_a_pdf_changed_between_reading_and_saving_saves_nothing(tmp_path: Path, monkeypatch):
    errors = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **k: errors.append((title, text)))
    controller, _app, exam = _setup(tmp_path)
    pdf = tmp_path / "Probe.pdf"
    pdf.write_bytes(b"%PDF eins")
    kbw = tmp_path / "Probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    source = with_source(controller, FakeCatalogSource(lambda path: catalog_data()))
    source.layouts = {"task": _layout(pdf)}
    link = read_link(str(kbw), source)
    pdf.write_bytes(b"%PDF neu exportiert")
    result = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", catalog_path=str(kbw)), folder_name="Mathe alt", catalog_link=link
    )
    assert result is None and errors[0][0] == "Speichern abgebrochen" and "neu einlesen" in errors[0][1]
    assert _saved(controller, exam).catalog_link is None
    assert not (Path(exam.folder_path) / ".korrektor_vorlage").exists() or not any((Path(exam.folder_path) / ".korrektor_vorlage").rglob("*.pdf"))


def test_an_outdated_pdf_keeps_the_points_and_offers_the_jump_once(tmp_path: Path, monkeypatch):
    asked = []
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **k: asked.append((title, text)) or "open")
    controller, _app, exam = _setup(tmp_path)
    kbw = tmp_path / "Probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    source = with_source(controller, FakeCatalogSource(lambda path: catalog_data()))
    source.layouts = {"task": {"status": STATUS_OUTDATED, "message": "Probe.pdf ist älter als die Klausur."}}
    updated = controller.edit_exam_details_immediate(
        exam=exam, details=ExamDetails("Mathe", catalog_path=str(kbw)), folder_name="Mathe alt", catalog_link=read_link(str(kbw), source)
    )
    assert updated.catalog_link.catalog.task("1A").points == 2  # points yes ...
    assert updated.catalog_link.layout == PrintLayout(STATUS_OUTDATED, "Probe.pdf ist älter als die Klausur.")  # ... layout no
    assert len(asked) == 1 and "älter als die Klausur" in asked[0][1]
    assert source.opened == [str(kbw)]


def test_a_broken_layout_never_blocks_the_points(tmp_path: Path):
    kbw = tmp_path / "Probe.kbw"
    kbw.write_text("x", encoding="utf-8")
    source = FakeCatalogSource(lambda path: catalog_data())
    source.layouts = {"task": {"status": "ok", "pages": [], "regions": [{"code": "1A", "page": 1, "box": [0, 0, 1, 1]}]}}
    link = read_link(str(kbw), source)
    assert link.layout.status == STATUS_MISSING and "Seite" in link.layout.message and link.template_sources == {}
    assert link.solution_layout is None  # the source said nothing about the solution


def test_editing_expectations_keeps_the_layout_and_only_the_catalog_changes():
    layout = PrintLayout(STATUS_OUTDATED, "alt")
    link = CatalogLink("k.kbw", "t", catalog_data(), layout, None, {"x": "y"})
    edited = link.with_catalog(dict(catalog_data(), title="Neu"), "t2")
    assert (edited.layout, edited.read_at, edited.catalog_data["title"], edited.template_sources) == (layout, "t2", "Neu", {})
    assert link.reads_the_same_as(CatalogLink("k.kbw", "später", catalog_data(), layout))
    assert not link.reads_the_same_as(CatalogLink("k.kbw", "t", catalog_data())) and not link.reads_the_same_as(None)
    assert link.without_layout().layout is None
