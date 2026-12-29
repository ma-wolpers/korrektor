"""Hintergrund-Takt (`main_window_pdf_mark_background.py`) against real PDFs, with a test clock.

The session window has the timer's work switched off (`conftest.py`); these
tests call `_pdf_sync_step` themselves, move ``_pdf_sync_clock`` forward and
answer the user-idle query themselves, so "3 s quiet" takes no real time.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import fitz
import pytest

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui import main_window_batch_export as batch_module
from korrektor.adapters.gui.main_window_pdf_mark_background import IDLE_SECONDS
from korrektor.core.domain.models import (
    ExamProject,
    PdfAnnotation,
    RegionAssignment,
    RegionBox,
    StudentExam,
    TaskDefinition,
    utc_now_iso,
)
from korrektor.infrastructure.pdf.mark_writeback import pdf_has_marker_stamps


class _Clock:
    """Test clock; ``idle_ms`` is what bw-gui's `user_idle_ms` would report (default: user away)."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.idle_ms: int | None = 60_000

    def __call__(self) -> float:
        return self.now


def _pdf(path: Path) -> None:
    document = fitz.open()
    document.new_page(width=200, height=300)
    document.save(path)
    document.close()


@pytest.fixture
def sync_window(tmp_path: Path, korrektor_window, monkeypatch):
    """The session window in the correction with a two-person exam (one mark each) and a test clock."""
    folder = tmp_path / "exam"
    folder.mkdir()
    for name in ("Alice", "Bob"):
        _pdf(folder / f"{name}.pdf")
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-bg", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now,
        standard_page_count=1,
        students=[
            StudentExam(student_id="alice", display_name="Alice", pdf_filename="Alice.pdf", pdf_page_count=1),
            StudentExam(student_id="bob", display_name="Bob", pdf_filename="Bob.pdf", pdf_page_count=1),
        ],
        regions=[RegionAssignment("r-a", "", 1, RegionBox(0, 0, 100, 100), ["1A"], ["A"], is_read_complete=True)],
        tasks=[TaskDefinition(code="1A", name="1A", max_points=10.0)],
        pdf_annotations=[
            PdfAnnotation(f"m-{name}", f"{name}.pdf", 1, "text", "8", "#d62828", 10.0, 10.0, task_code="1A", region_id="r-a")
            for name in ("Alice", "Bob")
        ],
    )
    window = korrektor_window
    window.deps.exam_repository.save_exam(exam)
    clock = _Clock()
    monkeypatch.setattr(window, "_pdf_sync_clock", clock)
    monkeypatch.setattr(window, "_pdf_sync_user_idle_ms", lambda: clock.idle_ms)
    monkeypatch.setattr(window, "_pdf_sync_signature", None)
    monkeypatch.setattr(window, "_pdf_sync_failed", {})
    monkeypatch.setattr(window, "_pdf_sync_changed_at", 0.0)
    monkeypatch.setattr(window, "_correction_mode_active", True)
    window._current_exam = exam
    try:
        yield window, clock, folder
    finally:
        window._current_exam = None
        window.invalidate_doc_cache(["Alice.pdf", "Bob.pdf"])


def _mtimes(folder: Path) -> dict[str, int]:
    return {name: (folder / f"{name}.pdf").stat().st_mtime_ns for name in ("Alice", "Bob")}


def test_after_quiet_one_pdf_per_step_then_nothing_until_the_next_change(sync_window) -> None:
    window, clock, folder = sync_window
    exam_file = window.deps.exam_repository.exam_file_for(window._current_exam)
    exam_written = exam_file.stat().st_mtime_ns

    window._pdf_sync_step()  # notices the exam
    assert window._pdf_status_var.get() == "PDFs werden geprüft …"
    clock.now += IDLE_SECONDS - 0.5
    window._pdf_sync_step()
    assert not pdf_has_marker_stamps(folder / "Alice.pdf")  # not quiet long enough

    clock.now += 1.0
    window._pdf_sync_step()
    assert pdf_has_marker_stamps(folder / "Alice.pdf") and not pdf_has_marker_stamps(folder / "Bob.pdf")
    assert window._pdf_status_var.get() == "PDFs: 1 ausstehend"
    window._pdf_sync_step()
    assert pdf_has_marker_stamps(folder / "Bob.pdf")
    assert window._pdf_status_var.get() == "PDFs aktuell"

    written = _mtimes(folder)
    clock.now += 60
    window._pdf_sync_step()
    assert _mtimes(folder) == written
    assert exam_file.stat().st_mtime_ns == exam_written  # the background never saves the exam

    # A moved mark (saved like every change) rewrites only that person's PDF, after quiet again.
    exam = window._current_exam
    exam.pdf_annotations[0].x = 20.0
    window.deps.exam_repository.save_exam(exam)
    window._pdf_sync_step()
    assert window._pdf_status_var.get() == "PDFs: Änderung ausstehend"
    clock.now += IDLE_SECONDS + 5
    clock.idle_ms = 800  # still typing (in the comment field, say): wait
    window._pdf_sync_step()
    assert _mtimes(folder) == written
    clock.idle_ms = None  # platform cannot tell: the quiet time since the change alone counts
    window._pdf_sync_step()
    after = _mtimes(folder)
    assert after["Alice"] != written["Alice"] and after["Bob"] == written["Bob"]


def test_a_drag_pauses_and_a_failing_pdf_is_not_retried_until_it_changes(sync_window, monkeypatch) -> None:
    window, clock, folder = sync_window
    window._pdf_sync_step()
    clock.now += IDLE_SECONDS + 1

    monkeypatch.setattr(window, "_mark_gesture", object())
    window._pdf_sync_step()
    assert not pdf_has_marker_stamps(folder / "Alice.pdf")
    monkeypatch.setattr(window, "_mark_gesture", None)

    attempts: list[str] = []
    real_write = window._write_pdf_marks

    def failing_for_alice(exam, pdf, marks, **options):
        attempts.append(pdf)
        if pdf == "Alice.pdf":
            raise PermissionError("in Acrobat geöffnet")
        real_write(exam, pdf, marks, **options)

    monkeypatch.setattr(window, "_write_pdf_marks", failing_for_alice)
    for _ in range(4):
        window._pdf_sync_step()
    assert attempts == ["Alice.pdf", "Bob.pdf"]
    assert window._pdf_status_var.get() == "PDFs: 1 nicht schreibbar"
    assert "Alice.pdf ließ sich nicht schreiben" in window._status_var.get()


def test_no_pdf_is_written_in_another_font_unasked(sync_window, monkeypatch) -> None:
    """The font of a text is missing on this computer: the background leaves that PDF alone, the button asks."""
    window, clock, folder = sync_window
    window._current_exam.pdf_annotations[0].text_font = "schrift-von-morgen"
    window.deps.exam_repository.save_exam(window._current_exam)
    window._pdf_sync_step()
    clock.now += IDLE_SECONDS + 1
    for _ in range(3):
        window._pdf_sync_step()
    stamped = lambda: [pdf_has_marker_stamps(folder / f"{name}.pdf") for name in ("Alice", "Bob")]  # noqa: E731
    assert stamped() == [False, True]
    assert "fehlt die Schrift schrift-von-morgen" in window._status_var.get()

    answers, questions = [False, True], []
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda title, text, **_: questions.append(text) or answers.pop(0))
    assert window._write_pdfs_now() is False and stamped() == [False, True]
    assert window._write_pdfs_now() is True and stamped() == [True, True]
    assert all("schrift-von-morgen" in text for text in questions)
    assert window._write_pdfs_now() is True and len(questions) == 2  # nothing pending, nothing to ask


def test_batch_export_writes_pending_pdfs_before_copying_them(sync_window, monkeypatch) -> None:
    """The export copies the working PDFs - at that moment they must already carry the marks."""
    window, _clock, folder = sync_window
    stamped_at_export: list[bool] = []

    def fake_export(**kwargs):
        stamped_at_export.extend(pdf_has_marker_stamps(folder / f"{name}.pdf") for name in ("Alice", "Bob"))
        return [], []

    variable = lambda value: SimpleNamespace(get=lambda: value)  # noqa: E731
    monkeypatch.setattr(batch_module, "filedialog", SimpleNamespace(askdirectory=lambda **_: str(folder / "export")))
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(window._controller, "export_students_batch", fake_export)
    monkeypatch.setattr(window, "_batch_export_scores", {}, raising=False)
    monkeypatch.setattr(window, "_batch_export_list", SimpleNamespace(curselection=lambda: (0, 1)), raising=False)
    monkeypatch.setattr(window, "_batch_export_section_vars", {}, raising=False)
    for name in ("chart_type", "chart_scope", "per_student_folders", "filename_template"):
        monkeypatch.setattr(window, f"_batch_export_{name}_var", variable(""), raising=False)

    window._run_batch_export()

    assert stamped_at_export == [True, True]
