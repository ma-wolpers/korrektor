"""Real-Tk checks of the Zuschnitt with a linked Blattwerk exam (synthetic exam and catalog, shared `korrektor_window`)."""

from __future__ import annotations

import pytest
from blattwerk_fixtures import manifest
from tk_test_support import build_pdf, settle

from app.core.domain.blattwerk_catalog import BlattwerkLink
from app.core.domain.models import ExamProject, StudentExam, utc_now_iso


@pytest.fixture
def catalog_window(korrektor_window, tmp_path):
    """Anna and Ben, 2 pages each, no regions or tasks yet; linked to the catalog 1A (2 P), 1B (3 P), 2 (2 P)."""
    window = korrektor_window
    folder = tmp_path / "exam"
    folder.mkdir()
    for name in ("Anna", "Ben"):
        build_pdf(folder / f"{name}.pdf", 2, name)
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-catalog",
        exam_name="Probe",
        folder_path=str(folder),
        created_at=now,
        updated_at=now,
        standard_page_count=2,
        students=[StudentExam(student_id=n.lower(), display_name=n, pdf_filename=f"{n}.pdf", page_count=2) for n in ("Anna", "Ben")],
        blattwerk=BlattwerkLink("probe.kbw", now, manifest()),
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_reading_mode()
    settle(window)
    yield window
    window._draft_regions.clear()
    window._return_to_overview()
    window.update()


def _draw_region(window) -> None:
    canvas = window._reading_canvas
    canvas.event_generate("<ButtonPress-1>", x=20, y=20)
    canvas.event_generate("<B1-Motion>", x=120, y=90)
    canvas.event_generate("<ButtonRelease-1>", x=120, y=90)
    settle(window)


def test_step1_offers_the_catalog_grouped_and_saving_takes_its_points(catalog_window):
    window = catalog_window
    assert window._reading_mode_title_var.get() == "Zuschnitt · Schritt 1: Superseiten"
    assert window._task_checklist_frame.winfo_manager() == "pack"
    assert window._save_region_button.winfo_manager() == "pack"
    assert list(window._task_check_boxes) == ["1A", "1B", "2"]
    assert window._task_check_boxes["1B"].cget("text") == "1B (3 P.)"

    _draw_region(window)
    assert window._selected_region_kind == "draft"
    window._quick_tasks_var.set("1")
    window._sync_task_checklist_from_editor()
    assert window._task_check_vars["1A"].get() and window._task_check_vars["1B"].get()
    window._task_check_boxes["2"].invoke()
    settle(window)
    assert window._quick_tasks_var.get() == "1A-B; 2"  # codes only, points come when saving

    window._commit_reading_fields_if_possible()
    settle(window)
    tasks = {task.code: task.max_points for task in window._current_exam.tasks}
    assert tasks == {"1A": 2.0, "1B": 3.0, "2": 2.0}


def test_deviating_points_are_kept_and_named_below_the_checklist(catalog_window):
    window = catalog_window
    _draw_region(window)
    window._quick_tasks_var.set("1b:4")
    window._sync_task_checklist_from_editor()
    assert window._task_checklist_hint_var.get().startswith("Anders als in Blattwerk: 1B 4 P (kbw 3 P)")
    window._commit_reading_fields_if_possible()
    settle(window)
    assert [(task.code, task.max_points) for task in window._current_exam.tasks] == [("1B", 4.0)]


def test_step1_without_catalog_keeps_its_plain_layout(catalog_window):
    window = catalog_window
    exam = window._current_exam
    exam.blattwerk = None
    window._refresh_region_editor()
    settle(window)
    assert window._task_checklist_frame.winfo_manager() == ""
    assert window._save_region_button.winfo_manager() == ""
