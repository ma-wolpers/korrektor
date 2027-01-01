"""Real-Tk test of a Nachscan in the Scan-Werkstatt: what is shown as new, the switch, and one run to the end (synthetic scans)."""

from __future__ import annotations

import time

import fitz
import pytest
from bw_gui.testing.theme_audit import audit_theme, format_findings
from bw_gui.theming import THEME_ORDER
from bw_gui.theming._theme_manager import get_theme
from tk_test_support import settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.main_window_scan_workshop_auto import auto_adjust_question
from korrektor.adapters.gui.page_origin_texts import NEW_TEXT, OLD_TEXT
from korrektor.adapters.gui.scan_workshop_texts import page_row, superpage_row
from korrektor.core.domain.models import ExamProject, PdfAnnotation, StudentExam, utc_now_iso
from korrektor.infrastructure.pdf.page_editing import PageEdit
from tests.scan_fixtures import image_pdf, other_scanner, render_gray, scan_image, scribble, template_pdf


@pytest.fixture
def nachscan_window(korrektor_window, tmp_path, monkeypatch):
    """Anna: old pages 1 and 3 (page 2 missing, marks on both), then the complete scan. Ben: complete from the start, nothing new."""
    window = korrektor_window
    infos: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda title, text, **_k: infos.append(text))
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: True)
    folder = tmp_path / "exam"
    folder.mkdir()
    template = template_pdf(tmp_path / "vorlage.pdf", pages=3)
    with fitz.open(template) as document:
        anna, ben = ([scribble(render_gray(document, number), seed=seed + number) for number in (1, 2, 3)] for seed in (0, 10))
    image_pdf(folder / "a.pdf", [anna[0], anna[2], *(scan_image(other_scanner(page), tilt_deg=0.6, shift_mm=(2, -1)) for page in anna)])
    image_pdf(folder / "b.pdf", ben)
    now = utc_now_iso()
    marks = [PdfAnnotation(f"m{place}", "a.pdf", place, "symbol", "✓", "#ff0000", 100.0, 200.0, page_level=True) for place in (1, 3)]
    exam = ExamProject(
        exam_id="exam-neu", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=3,
        students=[
            StudentExam("a", "Anna", "a.pdf", 5, missing_pages=(2,), added_pages=(4, 5, 6)),
            StudentExam("b", "Ben", "b.pdf", 3),
        ],
        pdf_annotations=marks,
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window.root.geometry("1100x700")
    window._start_scan_workshop()
    settle(window, 200)
    yield window, template, infos, monkeypatch
    window._cancel_scan_auto_adjust()
    if window._scan_session is not None:
        window._scan_session.discard()
    window._leave_scan_workshop()
    window._return_to_overview()
    window.update()


def _rows(window) -> list[tuple[str, tuple[str, ...]]]:
    """Status text and colour tag of every row of the page list."""
    tree = window._scan_view.page_tree
    return [(tree.item(row, "values")[5], tuple(tree.item(row, "tags"))) for row in tree.get_children()]


def _label(window) -> list[str]:
    """The label "neu"/"alt" on the page."""
    canvas = window._scan_view.canvas
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text" and canvas.itemcget(item, "text") in (NEW_TEXT, OLD_TEXT)]


def _run(window, monkeypatch, template) -> None:
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda *a, **k: "template")
    monkeypatch.setattr(dialog_services.filedialog, "askopenfilename", lambda **_k: str(template))
    window._start_scan_auto_adjust()
    deadline = time.monotonic() + 90
    while window._scan_auto_running() and time.monotonic() < deadline:
        settle(window, 20)
    assert not window._scan_auto_running()


def test_new_pages_are_marked_in_the_list_and_on_the_page_and_the_switch_shows_up(nachscan_window):
    window, *_rest = nachscan_window
    new, plain = (NEW_TEXT, ("scan_new",)), ("", ())
    assert _rows(window) == [plain, ("fehlt im Scan", ()), plain, new, new, new]
    assert _label(window) == [OLD_TEXT]
    window._scan_go_page(3)
    assert _label(window) == [NEW_TEXT]
    assert window._scan_view.only_new_switch.winfo_ismapped() and window._scan_view.only_new_var.get()
    window._scan_go_student(1)
    assert _label(window) == [] and all(row == plain for row in _rows(window))  # nothing new for Ben, so no "alt" either
    window._toggle_scan_superpage()
    settle(window, 300)
    assert [row[0] for row in _rows(window)[3:]] == ["1 neu"] * 3 and _label(window) == []
    window._toggle_scan_superpage()


def test_the_new_page_fills_the_gap_and_the_corrected_pages_stay_untouched_to_the_end(nachscan_window):
    window, template, infos, monkeypatch = nachscan_window
    _run(window, monkeypatch, template)
    session = window._scan_session
    anna = session.states["a.pdf"]
    # PDF pages: 1 and 2 old (Seite 1 and 3), 3-5 new (Seite 1-3)
    assert anna.order == [1, 4, 2, 3, 5] and not {1, 2} & set(anna.edits) and session.review_count() == 0
    assert not session.states["b.pdf"].is_changed()
    session.show("a.pdf", 1)
    window._render_scan_workshop()
    assert _rows(window)[3:] == [(f"{NEW_TEXT} · gelöscht · Dopplung von 1", ("scan_copy",)), (f"{NEW_TEXT} · gelöscht · Dopplung von 2", ("scan_copy",))]
    assert "1 neue Seite(n) eingeordnet, 5 alte unverändert." in infos[-1] and "2 Dopplung(en)" in infos[-1] and "0 weiße" in infos[-1]

    assert window._apply_scan_workshop()
    exam = window._current_exam
    student = exam.students[0]
    assert (student.pdf_page_count, student.missing_pages, student.added_pages) == (3, (), (2,))
    assert [(mark.page_number, mark.x, mark.y) for mark in exam.pdf_annotations] == [(1, 100.0, 200.0), (3, 100.0, 200.0)]
    assert [row[1] for row in _rows(window)] == [(), ("scan_new",), ()]


def test_with_the_switch_off_the_question_says_that_old_pages_move_too(nachscan_window):
    window, _template, _infos, monkeypatch = nachscan_window
    asked: list[str] = []
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda _title, text, *_a, **_k: asked.append(text))
    window._start_scan_auto_adjust()
    window._scan_view.only_new_switch.invoke()
    assert "auch die alten" in window._status_var.get()
    window._start_scan_auto_adjust()
    assert "Alte Seiten bleiben, wie sie sind" in asked[0] and "auch für die alten" in asked[1]


def test_the_switch_leaves_room_for_the_other_buttons_and_follows_every_theme(nachscan_window):
    window, *_rest = nachscan_window
    window.root.geometry("900x420")
    settle(window, 250)
    right = window.root.winfo_rootx() + window.root.winfo_width()
    actions = window._scan_view.only_new_switch.master
    for child in actions.winfo_children():
        if "text" in child.keys() and str(child.cget("text")):
            assert child.winfo_ismapped() and child.winfo_width() >= child.winfo_reqwidth(), child.cget("text")
            assert child.winfo_rootx() + child.winfo_width() <= right, child.cget("text")
    before = window._tooltip_theme_key
    try:
        for theme_key in THEME_ORDER:
            window.apply_theme(theme_key)
            window.update_idletasks()
            findings = audit_theme(window._scan_workshop_view, get_theme(theme_key).values())
            assert not findings, f"{theme_key}:\n{format_findings(findings)}"
    finally:
        window.apply_theme(before)


def test_texts_of_new_pages():
    assert page_row(2, 4, PageEdit(rotation_deg=1.0), 2, "unsicher", new=True)[5] == f"{NEW_TEXT} · geändert · unsicher"
    assert superpage_row(2, [PageEdit()] * 3, [None] * 3, [""] * 3, 1, 3)[5] == "3 neu · 1 fehlt"
    assert "Schalter" not in auto_adjust_question(only_new=False, has_new=False)
