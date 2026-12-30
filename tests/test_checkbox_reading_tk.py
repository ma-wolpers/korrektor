"""Real-Tk test of "Kreuze lesen" (Schulpilot Stufe 2.12; synthetic exam, print and scans only)."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import fitz
import pytest
from catalog_fixtures import catalog_data
from test_checkbox_reading import _DPI, _scan, _template
from tk_test_support import settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.model_regions import RegionAssignment, RegionBox
from korrektor.core.domain.models import ExamProject, StudentExam, TaskDefinition, utc_now_iso
from korrektor.core.domain.print_layout import STATUS_OK, PrintLayout
from tests.scan_fixtures import image_pdf, render_gray

_COPY = ".korrektor_vorlage/0123456789abcdef/vorlage.pdf"


def _field(option: int, code: str, correct: bool) -> dict:
    x = 100.0 + 70 * option
    return {"kind": "mc", "code": code, "part": None, "block": 3, "group": 0, "option": option, "correct": correct, "page": 1, "box": [x, 199.0, x + 9.7, 214.0]}


# Anna: cross (0) and tick (1) on the two right boxes of 1A, speck (2) = empty; 1B: filled box (3) = unclear, empty (4).
_FIELDS = (_field(0, "1A", True), _field(1, "1A", True), _field(2, "1A", False), _field(3, "1B", False), _field(4, "1B", True))


def _open(window, tmp_path: Path) -> None:
    folder = tmp_path / "exam"
    folder.mkdir()
    template = _template(tmp_path / "vorlage.pdf")
    (folder / _COPY).parent.mkdir(parents=True)
    shutil.copyfile(template, folder / _COPY)
    _scan(template, folder / "a.pdf")
    document = fitz.open(template)
    image_pdf(folder / "b.pdf", [render_gray(document, 1, dpi=_DPI)], dpi=_DPI)  # Ben ticked nothing
    document.close()
    now = utc_now_iso()
    layout = PrintLayout(STATUS_OK, pages=((595.0, 842.0),), answer_fields=_FIELDS, template=_COPY)
    exam = ExamProject(
        exam_id="exam-crosses", exam_name="Probe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=1,
        students=[StudentExam(student_id=s, display_name=name, pdf_filename=f"{s}.pdf", pdf_page_count=1) for s, name in (("a", "Anna"), ("b", "Ben"))],
        tasks=[TaskDefinition("1A", "1A", 2.0), TaskDefinition("1B", "1B", 1.0)],
        regions=[RegionAssignment("sup", "", 1, RegionBox(40, 150, 555, 300), ["1A", "1B"], ["A"])],
        catalog_link=CatalogLink("probe.kbw", now, catalog_data(), layout),
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_correction_mode()
    settle(window, 150)


@pytest.fixture
def crosses(korrektor_window, monkeypatch):
    window = korrektor_window
    shown: list[str] = []
    asked: list[str] = []
    answers: list[bool | None] = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda _title, text, **_k: shown.append(text))
    monkeypatch.setattr(dialog_services.messagebox, "askyesnocancel", lambda _title, text, **_k: (asked.append(text), answers.pop(0))[1])
    yield window, shown, asked, answers
    window._cancel_checkbox_reading()
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window.update()


def _read(window) -> None:
    window._checkbox_button.invoke()
    deadline = time.monotonic() + 30
    while window._checkbox_run is not None and time.monotonic() < deadline:
        settle(window, 20)
    assert window._checkbox_run is None


def _points(window) -> dict:
    return window.deps.score_repository.load_scores(exam=window._current_exam)


def test_reading_writes_one_undo_step_names_what_to_check_and_never_sets_fertig(crosses, tmp_path):
    window, shown, asked, _answers = crosses
    _open(window, tmp_path)
    assert window._checkbox_button.winfo_manager() == "pack"
    _read(window)
    assert _points(window) == {"a": {"1A": 2.0}, "b": {"1A": 0.0, "1B": 0.0}}
    assert not asked and len(shown) == 1 and "Zu prüfen" in shown[0] and "Anna: 1B" in shown[0]
    assert not window._current_exam.person_task_completions
    assert "3 Punktwert(e) übernommen, 1 zu prüfen" in window._status_var.get()

    window._go_to_correction_task("1B", cursor=0)
    settle(window)
    assert "Bei 1B ist ein Kästchen unklar" in window._correction_notice_var.get()

    window._controller.undo()
    settle(window)
    assert _points(window) == {}


def test_differing_points_are_asked_about_once_and_kept_on_no(crosses, tmp_path):
    window, _shown, asked, answers = crosses
    _open(window, tmp_path)
    assert window._controller.save_score_immediate(exam=window._current_exam, student_id="b", task_code="1A", points_text="1,5", max_points_text="2")
    answers.append(False)
    _read(window)
    assert len(asked) == 1 and "Ben 1A: 1,5 → 0 P" in asked[0]
    assert _points(window) == {"a": {"1A": 2.0}, "b": {"1A": 1.5, "1B": 0.0}}

    answers.append(None)  # Abbrechen: nothing at all
    window._controller.undo()
    settle(window)
    before = _points(window)
    _read(window)
    assert _points(window) == before


def test_the_button_stays_away_without_check_boxes(korrektor_window, tmp_path, monkeypatch):
    from test_correction_solution_tk import _open as open_without_boxes

    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    window = korrektor_window
    open_without_boxes(window, tmp_path, None)
    try:
        assert window._checkbox_button.winfo_manager() == ""
    finally:
        window._stop_correction_mode(silent=True)
        window._return_to_overview()
        window.update()
