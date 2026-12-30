"""Real-Tk test of "Bereiche aus Blattwerk" in Zuschnitt Schritt 1 (synthetic exam, catalog 1A, 1B, 2 and scans only)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import fitz
import pytest
from catalog_fixtures import catalog_data
from tk_test_support import settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.model_regions import RegionAssignment, RegionBox
from korrektor.core.domain.models import ExamProject, StudentExam, TaskDefinition, utc_now_iso
from korrektor.core.domain.print_layout import STATUS_OK, LayoutRegion, PrintLayout
from tests.scan_fixtures import image_pdf, render_gray, scan_image, scribble, shrunk_print, template_pdf

_COPY = ".korrektor_vorlage/0123456789abcdef/vorlage.pdf"
_LAYOUT = PrintLayout(
    STATUS_OK,
    pages=((595.0, 842.0),) * 2,
    regions=(
        LayoutRegion("1A", 1, RegionBox(40.0, 100.0, 555.0, 400.0)),
        LayoutRegion("1B", 1, RegionBox(40.0, 400.0, 555.0, 800.0)),
        LayoutRegion("2", 2, RegionBox(40.0, 60.0, 555.0, 700.0)),
    ),
    template=_COPY,
)


def _open(window, tmp_path: Path, *, aligned: bool, regions: list[RegionAssignment] | None = None, tasks=()) -> None:
    """Anna and Ben; ``aligned``: Anna lies on the print, Ben's page 2 is 5 mm off - else both are shrunk prints."""
    folder = tmp_path / "exam"
    folder.mkdir()
    template = template_pdf(tmp_path / "vorlage.pdf", pages=2)
    (folder / _COPY).parent.mkdir(parents=True)
    shutil.copyfile(template, folder / _COPY)
    document = fitz.open(template)
    pages = [scribble(render_gray(document, number), seed=number) for number in (1, 2)]
    document.close()
    if aligned:
        image_pdf(folder / "a.pdf", pages)
        image_pdf(folder / "b.pdf", [pages[0], scan_image(pages[1], shift_mm=(5.0, 0.0))])
    else:
        for pdf in ("a.pdf", "b.pdf"):
            image_pdf(folder / pdf, [shrunk_print(page, 0.95) for page in pages])
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-template", exam_name="Probe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=2,
        students=[StudentExam(student_id=s, display_name=name, pdf_filename=f"{s}.pdf", pdf_page_count=2) for s, name in (("a", "Anna"), ("b", "Ben"))],
        tasks=list(tasks), regions=list(regions or []), catalog_link=CatalogLink("probe.kbw", now, catalog_data(), _LAYOUT),
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)


@pytest.fixture
def zuschnitt(korrektor_window, monkeypatch):
    window = korrektor_window
    infos: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda _title, text, **_k: infos.append(text))
    yield window, infos, monkeypatch
    window._cancel_template_regions()
    window._draft_regions.clear()
    window._return_to_overview()
    window.update()


def _wait(window, seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    while window._template_regions_run is not None and time.monotonic() < deadline:
        settle(window, 20)
    assert window._template_regions_run is None


def _superseiten(window) -> list[tuple[int, list[str], tuple[float, ...]]]:
    regions = [region for region in window._current_exam.regions if not region.is_single_page]
    return sorted((region.page_number, region.task_codes, tuple(region.box.to_dict().values())) for region in regions)


def test_starting_step1_places_the_printed_regions_as_one_undo_step_and_names_who_is_off(zuschnitt, tmp_path):
    window, infos, _monkeypatch = zuschnitt
    _open(window, tmp_path, aligned=True)
    window._start_reading_mode()
    assert window._template_regions_button.winfo_manager() == "pack"
    _wait(window)
    assert _superseiten(window) == [
        (1, ["1A"], (40.0, 100.0, 555.0, 400.0)), (1, ["1B"], (40.0, 400.0, 555.0, 800.0)), (2, ["2"], (40.0, 60.0, 555.0, 700.0)),
    ]
    assert {task.code: task.max_points for task in window._current_exam.tasks} == {"1A": 2.0, "1B": 3.0, "2": 2.0}
    assert len(infos) == 1 and "Ben: Seite 2" in infos[0]

    window._controller.undo()
    settle(window)
    assert _superseiten(window) == []


def test_scans_not_laid_onto_the_print_get_no_regions_and_opening_says_it_only_in_the_status_line(zuschnitt, tmp_path):
    window, infos, _monkeypatch = zuschnitt
    _open(window, tmp_path, aligned=False)
    window._start_reading_mode()
    _wait(window)
    assert _superseiten(window) == [] and infos == [] and "Auto-Justierung" in window._status_var.get()

    window._on_template_regions_button()
    _wait(window)
    assert _superseiten(window) == [] and len(infos) == 1 and "Mit Blattwerk-Klausur" in infos[0]


def test_replacing_all_keeps_the_region_of_the_same_task_and_page_and_removes_the_rest(zuschnitt, tmp_path):
    window, infos, monkeypatch = zuschnitt
    old = [
        RegionAssignment("own-1a", "", 1, RegionBox(10.0, 10.0, 200.0, 200.0), ["1A"], ["A"]),
        RegionAssignment("stray", "", 1, RegionBox(300.0, 500.0, 500.0, 700.0), ["2"], ["B"]),
    ]
    _open(window, tmp_path, aligned=True, regions=old, tasks=[TaskDefinition("1A", "1A", 2.0), TaskDefinition("2", "2", 2.0)])
    window._start_reading_mode()
    assert window._template_regions_run is None  # regions exist: nothing by itself
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda *_a, **_k: "replace")
    window._on_template_regions_button()
    _wait(window)
    by_id = {region.region_id: region for region in window._current_exam.regions}
    assert "stray" not in by_id and tuple(by_id["own-1a"].box.to_dict().values()) == (40.0, 100.0, 555.0, 400.0)
    assert [codes for _page, codes, _box in _superseiten(window)] == [["1A"], ["1B"], ["2"]]
    assert "1 entfernt" in window._status_var.get()

    window._controller.undo()
    settle(window)
    assert sorted(region.region_id for region in window._current_exam.regions) == ["own-1a", "stray"]
