"""Real-Tk test of the Scan-Werkstatt Auto-Justierung (synthetic scans only)."""

from __future__ import annotations

import shutil
import time
from dataclasses import replace
from pathlib import Path

import fitz
import pytest
from tk_test_support import settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.models import ExamProject, StudentExam, utc_now_iso
from korrektor.core.domain.print_layout import STATUS_OK, PrintLayout
from korrektor.infrastructure.repositories.template_copies import stored_template
from tests.catalog_fixtures import catalog_data
from tests.scan_fixtures import blank_image, image_pdf, render_gray, scan_image, scribble, template_pdf


def _open_scanned_exam(window, tmp_path):
    """Anna: shuffled, one page upside down, a white back side; Ben and Cleo in order (the majority without template)."""
    folder = tmp_path / "exam"
    folder.mkdir()
    template = template_pdf(tmp_path / "vorlage.pdf", pages=3)
    document = fitz.open(template)
    pages = [scribble(render_gray(document, number), seed=number) for number in (1, 2, 3)]
    document.close()
    image_pdf(folder / "a.pdf", [scan_image(pages[2], tilt_deg=1.0), blank_image(), scan_image(pages[0], upside_down=True), pages[1]])
    image_pdf(folder / "b.pdf", [scan_image(pages[0], tilt_deg=-0.7, shift_mm=(3, 2)), pages[1], pages[2]])
    image_pdf(folder / "c.pdf", [pages[0], scan_image(pages[1], tilt_deg=0.5), pages[2]])
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-auto", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=3,
        students=[
            StudentExam(student_id="a", display_name="Anna", pdf_filename="a.pdf", pdf_page_count=4),
            StudentExam(student_id="b", display_name="Ben", pdf_filename="b.pdf", pdf_page_count=3),
            StudentExam(student_id="c", display_name="Cleo", pdf_filename="c.pdf", pdf_page_count=3),
        ],
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    return template


@pytest.fixture
def auto_window(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    infos: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda title, text, **_k: infos.append(text))
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: True)
    template = _open_scanned_exam(window, tmp_path)
    window.root.geometry("1100x700")
    window._start_scan_workshop()
    settle(window, 150)
    yield window, template, infos, monkeypatch
    window._cancel_scan_auto_adjust()
    if window._scan_session is not None:
        window._scan_session.discard()
    window._leave_scan_workshop()
    window._return_to_overview()
    window.update()


def _wait_until_done(window, seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    while window._scan_auto_running() and time.monotonic() < deadline:
        settle(window, 20)
    assert not window._scan_auto_running()


def test_auto_correction_without_template_fills_the_pending_edits(auto_window):
    window, _template, infos, monkeypatch = auto_window
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda *a, **k: "none")
    window._start_scan_auto_adjust()
    assert window._scan_auto_running()
    window._scan_rotate_key(1)  # edits are ignored while the analysis runs
    _wait_until_done(window)

    session = window._scan_session
    anna = session.states["a.pdf"]
    assert anna.order == [3, 4, 1, 2] and anna.edit_for(2).deleted
    assert abs(anna.edit_for(3).rotation_deg) == pytest.approx(180.0, abs=0.2)
    assert session.states["b.pdf"].order == [1, 2, 3]
    assert len(infos) == 1 and "3 Person(en) bearbeitet" in infos[0]
    assert window._scan_view.pending_var.get().startswith("Offene Änderungen: 3")
    assert "vorbelegt" in window._status_var.get()


def test_auto_correction_with_template_and_cancel(auto_window):
    window, template, infos, monkeypatch = auto_window
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda *a, **k: "template")
    monkeypatch.setattr(dialog_services.filedialog, "askopenfilename", lambda **_k: str(template))

    window._start_scan_auto_adjust()
    window._leave_scan_workshop()  # Esc / "Zurück": only cancels, the view stays
    assert not window._scan_auto_running() and window._active_view == "scan_workshop"
    assert not window._scan_session.changed_pdfs() and "abgebrochen" in window._status_var.get()

    window._start_scan_auto_adjust()
    _wait_until_done(window)
    assert window._scan_session.states["a.pdf"].order == [3, 4, 1, 2]
    assert [window._scan_session.slot_number("a.pdf", page) for page in (3, 4, 1, 2)] == [1, 2, 3, None]
    assert "aus der Vorlage" in infos[-1]


def test_with_a_stored_blattwerk_exam_its_copy_is_offered_first_and_used_without_a_file_dialog(auto_window):
    window, template, infos, monkeypatch = auto_window
    name = ".korrektor_vorlage/0123456789abcdef/vorlage.pdf"
    copy = Path(window._current_exam.folder_path) / name
    copy.parent.mkdir(parents=True)
    shutil.copyfile(template, copy)
    layout = PrintLayout(STATUS_OK, pages=((595.0, 842.0),) * 3, template=name)
    window._current_exam = replace(window._current_exam, catalog_link=CatalogLink("k.kbw", "t", catalog_data(), layout))
    offered: list[list[str]] = []
    monkeypatch.setattr(
        dialog_services.choicedialog, "askchoice", lambda _title, _text, options, **_k: offered.append([o.key for o in options]) or "blattwerk"
    )
    monkeypatch.setattr(dialog_services.filedialog, "askopenfilename", lambda **_k: pytest.fail("no file dialog for the stored copy"))
    window._start_scan_auto_adjust()
    _wait_until_done(window)
    assert offered == [["blattwerk", "template", "none"]]
    assert window._scan_session.states["a.pdf"].order == [3, 4, 1, 2] and "aus der Vorlage" in infos[-1]

    window._current_exam = replace(window._current_exam, catalog_link=CatalogLink("k.kbw", "t", catalog_data(), replace(layout, status="outdated")))
    assert stored_template(window._current_exam) is None  # an outdated layout never aligns onto a stale print
