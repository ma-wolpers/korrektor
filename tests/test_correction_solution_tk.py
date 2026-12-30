"""Real-Tk test of the correction module "Lösung" (Schulpilot Stufe 2.11; synthetic exam, catalog and solution PDF only)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from catalog_fixtures import catalog_data
from test_correction_segments_tk import _exam
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.main_window_correction_panel import MODULE_SOLUTION
from korrektor.adapters.gui.main_window_correction_steps import CORRECTION_STEP_RESULTS, CORRECTION_STEP_TASKS
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.model_regions import RegionBox
from korrektor.core.domain.models import utc_now_iso
from korrektor.core.domain.print_layout import STATUS_OK, STATUS_OUTDATED, LayoutRegion, PrintLayout
from tests.scan_fixtures import template_pdf

_COPY = ".korrektor_vorlage/fedcba9876543210/loesung.pdf"
_SOLUTION = PrintLayout(
    STATUS_OK,
    pages=((595.0, 842.0),) * 2,
    regions=(
        LayoutRegion("1A", 1, RegionBox(40.0, 100.0, 555.0, 300.0)),
        LayoutRegion("1B", 1, RegionBox(40.0, 700.0, 555.0, 842.0)),  # over the page break
        LayoutRegion("1B", 2, RegionBox(40.0, 40.0, 555.0, 200.0)),
    ),
    template=_COPY,
)


def _open(window, tmp_path: Path, solution: PrintLayout | None, *, copy: bool = True) -> None:
    """The segment test's exam (1A, 1B, 2A; Anna and Ben) linked to a catalog with this solution layout, then Korrektur."""
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "Anna.pdf", 2, "Anna")
    build_pdf(folder / "Ben.pdf", 1, "Ben")
    if copy:
        (folder / _COPY).parent.mkdir(parents=True)
        shutil.copyfile(template_pdf(tmp_path / "loesung.pdf", pages=2), folder / _COPY)
    exam = _exam(folder)
    exam.catalog_link = CatalogLink("probe.kbw", utc_now_iso(), catalog_data(), None, solution)
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_correction_mode()
    settle(window, 150)


@pytest.fixture
def correction(korrektor_window, monkeypatch):
    window = korrektor_window
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    yield window
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window.update()


def _shown(window) -> bool:
    return bool(window._correction_panel.module(MODULE_SOLUTION).winfo_ismapped())


def _note(window) -> str:
    canvas = window._solution_canvas
    return " ".join(canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text")


def test_the_solution_of_the_task_stands_beside_the_submission_and_stays_when_the_person_changes(correction, tmp_path):
    window = correction
    _open(window, tmp_path, _SOLUTION)
    assert _shown(window) and window._selected_correction_task()[0] == "1A"
    assert len(window._solution_photos) == 1
    width = window._solution_canvas.winfo_width()
    assert width - 2 <= window._solution_photos[0].width() <= width  # as wide as the column, never asking for more
    first = window._solution_photos[0]

    window._change_correction_student(1)
    settle(window)
    assert window._solution_photos[0] is first  # the solution belongs to the task: nothing drawn again

    window._cycle_correction_task(1)
    settle(window)
    assert window._selected_correction_task()[0] == "1B" and len(window._solution_photos) == 2  # both parts of the page break


def test_a_task_the_solution_lacks_says_so_and_schritt_2_hides_the_module(correction, tmp_path):
    window = correction
    _open(window, tmp_path, _SOLUTION)
    window._cycle_correction_task(2)
    settle(window)
    assert window._selected_correction_task()[0] == "2A"
    assert not window._solution_photos and _note(window) == "Zu 2A steht nichts in der Lösung."

    window._switch_correction_step(CORRECTION_STEP_RESULTS)
    settle(window)
    assert not _shown(window)
    window._switch_correction_step(CORRECTION_STEP_TASKS)
    settle(window)
    assert _shown(window)


@pytest.mark.parametrize(
    ("solution", "copy"),
    [(None, True), (PrintLayout(STATUS_OUTDATED, "Bitte neu exportieren"), True), (_SOLUTION, False)],
    ids=["no solution", "outdated", "copy gone"],
)
def test_without_a_usable_solution_there_is_no_module(correction, tmp_path, solution, copy):
    window = correction
    _open(window, tmp_path, solution, copy=copy)
    assert not _shown(window) and not window._solution_photos
