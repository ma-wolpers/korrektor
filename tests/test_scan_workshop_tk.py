"""Real-Tk test of the Scan-Werkstatt view (synthetic data only)."""

from __future__ import annotations

import pytest
from tk_test_support import FOCUS_ONLY, build_pdf, pdf_texts, settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.models import ExamProject, StudentExam, utc_now_iso
from korrektor.core.domain.scan_page_order import MissingPage
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoPagePlan
from bw_gui.contracts.events import EventResult
from bw_gui.runtime import combobox_selection


def _open_exam(window, tmp_path):
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "a.pdf", 3, "A")
    build_pdf(folder / "b.pdf", 2, "B")
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-scan", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=2,
        students=[
            StudentExam(student_id="a", display_name="Anna", pdf_filename="a.pdf", pdf_page_count=3),
            StudentExam(student_id="b", display_name="Ben", pdf_filename="b.pdf", pdf_page_count=2),
        ],
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    return folder


def _crosshair_lines(canvas):
    return [item for item in canvas.find_all() if canvas.type(item) == "line"]


@pytest.fixture
def scan_window(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: True)
    folder = _open_exam(window, tmp_path)
    window.root.geometry("1100x700")
    window._start_scan_workshop()
    settle(window, 250)
    yield window, folder
    if window._scan_session is not None:
        window._scan_session.discard()
    window._leave_scan_workshop()
    window._return_to_overview()
    window.update()


def test_crosshair_starts_centred_stays_after_click_and_navigation(scan_window):
    window, _folder = scan_window
    session, view = window._scan_session, window._scan_view
    assert session.crosshair == (0.5, 0.5) and len(_crosshair_lines(view.canvas)) == 2
    assert view.key_help_var.get().startswith("Links/Rechts: Person · ")  # key line read from the bindings on entering

    left, top, width, height = view.image_box
    view.canvas.event_generate("<ButtonPress-1>", x=int(left + width * 0.25), y=int(top + height * 0.1))
    settle(window)
    clicked = session.crosshair
    assert clicked[0] == pytest.approx(0.25, abs=0.02) and clicked[1] == pytest.approx(0.1, abs=0.02)

    window._scan_go_page(1)
    window._scan_go_student(1)
    settle(window)
    assert window._scan_session.crosshair == clicked and len(_crosshair_lines(view.canvas)) == 2
    assert "Ben" in view.info_var.get()


def test_bars_stay_visible_in_a_small_window(scan_window):
    window, _folder = scan_window
    window.root.geometry("900x420")
    settle(window, 250)
    bottom = window.root.winfo_rooty() + window.root.winfo_height()
    button = window._scan_view.delete_button
    assert button.winfo_ismapped() and button.winfo_rooty() + button.winfo_height() <= bottom


def test_apply_from_the_view_changes_the_pdf_and_keeps_the_crosshair(scan_window):
    window, folder = scan_window
    window._scan_session.set_crosshair(0.3, 0.7)
    window._scan_go_page(1)
    window._scan_toggle_delete()
    window._scan_rotate_key(1)
    assert window._scan_view.pending_var.get().startswith("Offene Änderungen: 1")

    assert window._apply_scan_workshop()
    settle(window)
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 3"]
    assert window._scan_session.crosshair == (0.3, 0.7) and not window._scan_session.changed_pdfs()
    assert [student.pdf_page_count for student in window._current_exam.students] == [2, 2]


def _canvas_texts(canvas):
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]


def test_a_missing_page_is_entered_shown_applied_and_seen_in_the_superpage(scan_window):
    window, folder = scan_window
    view = window._scan_view
    window._scan_go_student(1)
    window._scan_insert_missing()
    settle(window)
    assert _canvas_texts(view.canvas) == ["Seite 1 fehlt im Scan"] and _crosshair_lines(view.canvas) == []
    assert "Ben (2/2) · Seite 1/3 fehlt im Scan" in view.info_var.get()
    assert str(view.delete_button.cget("text")) == "Lücke entfernen"
    row = view.page_tree.item(view.page_tree.get_children()[0], "values")
    assert (row[1], row[5]) == ("–", "fehlt im Scan")
    window._scan_rotate_key(1)
    assert "nichts zu bearbeiten" in window._status_var.get()

    assert window._apply_scan_workshop()
    settle(window)
    assert window._current_exam.students[1].missing_pages == (1,) and pdf_texts(folder / "b.pdf") == ["B 1", "B 2"]
    window._toggle_scan_superpage()
    _wait_for_image(window)
    assert "1 Person(en) · 1 ohne diese Seite" in view.info_var.get()
    assert view.page_tree.item(view.page_tree.get_children()[0], "values")[5] == "1 fehlt"
    window._scan_insert_missing()
    assert "Einzelseite" in window._status_var.get()
    window._toggle_scan_superpage()


@FOCUS_ONLY
def test_keys_navigate_rotate_and_delete(scan_window):
    window, _folder = scan_window
    canvas = window._scan_view.canvas
    canvas.focus_force()
    settle(window)
    for sequence in ("<Down>", "<Control-Right>", "<Delete>", "<Right>"):
        canvas.event_generate(sequence)
        settle(window)
    state = window._scan_session.states["a.pdf"]
    assert state.edit_for(2).rotation_deg == pytest.approx(window._scan_rotation_step_deg)
    assert state.edit_for(2).deleted and window._scan_session.student_index == 1


def test_ctrl_plus_minus_zoom_centres_on_the_crosshair_and_clicks_still_hit(scan_window):
    window, _folder = scan_window
    session, view = window._scan_session, window._scan_view
    session.set_crosshair(0.5, 0.9)
    window._render_scan_workshop()
    settle(window)
    fit_width = view.image_box[2]

    for _ in range(5):
        assert window._on_ctrl_plus_key(None) is EventResult.HANDLED
    settle(window)
    assert view.zoom_percent == 150 and view.image_box[2] == pytest.approx(fit_width * 1.5, abs=2)
    assert "Zoom 150 %" in view.info_var.get()
    assert view.canvas.yview()[0] > 0  # scrolled down towards the crosshair

    left, top, width, height = view.image_box  # canvas coordinates; the click arrives in window coordinates
    canvas = view.canvas
    canvas.event_generate("<ButtonPress-1>", x=int(left + 0.5 * width - canvas.canvasx(0)), y=int(top + 0.8 * height - canvas.canvasy(0)))
    settle(window)
    assert session.crosshair == pytest.approx((0.5, 0.8), abs=0.02)

    window._on_ctrl_minus_key(None)
    assert view.zoom_percent == 140
    assert window._on_ctrl_zero_key(None) is EventResult.HANDLED
    settle(window)
    assert view.zoom_percent == 100 and view.image_box[2] == pytest.approx(fit_width, abs=1)
    assert view.canvas.yview()[0] == 0 and "Zoom" not in view.info_var.get()



_CM = 72.0 / 2.54


def test_shift_buttons_and_fields(scan_window):
    window, _folder = scan_window
    assert window._scan_shift_key(1, 0) is EventResult.HANDLED
    edit = window._scan_session.current_edit
    assert edit.offset_x_pt == pytest.approx(window._scan_shift_step_cm * _CM) and edit.rotation_deg == 0.0
    assert "Verschiebung +0.5/+0.0 cm" in window._scan_view.info_var.get()

    window._scan_view.shift_x_var.set("0")
    window._scan_view.shift_y_var.set("1,5 cm")
    window._flush_scan_shift()
    edit = window._scan_session.current_edit
    assert (edit.offset_x_pt, edit.offset_y_pt) == pytest.approx((0.0, 1.5 * _CM))
    assert window._scan_view.shift_y_var.get() == "1,5"


def test_shift_arrow_outside_the_scan_workshop_keeps_plain_arrow_behaviour(scan_window, monkeypatch):
    window, _folder = scan_window
    seen = []
    monkeypatch.setattr(window, "_on_right_key", lambda event: seen.append("right"))
    monkeypatch.setattr(window, "_active_view", "detail")

    window._on_shift_arrow_key(1, None)

    assert seen == ["right"] and window._scan_session.current_edit.rotation_deg == 0.0


@FOCUS_ONLY
def test_shift_arrow_turns_90_and_ctrl_shift_arrows_shift_without_side_effects(scan_window):
    window, _folder = scan_window
    canvas = window._scan_view.canvas
    canvas.focus_force()
    settle(window)
    # Without the OS keyboard focus the key never arrives (flaky 1 of 3 runs) - skip
    # instead of failing, like the other focus tests.
    if window.root.focus_get() is not canvas:
        pytest.skip("no OS keyboard focus available")

    canvas.event_generate("<Shift-Right>")
    settle(window)
    session = window._scan_session
    assert session.current_edit.rotation_deg == pytest.approx(90.0) and session.student_index == 0

    canvas.event_generate("<Control-Shift-Right>")
    canvas.event_generate("<Control-Shift-Down>")
    settle(window)
    edit = session.current_edit
    step = window._scan_shift_step_cm * _CM
    assert (edit.offset_x_pt, edit.offset_y_pt) == pytest.approx((step, step))
    assert edit.rotation_deg == pytest.approx(90.0) and session.student_index == 0 and session.position == 1


def test_leaving_with_apply_asks_only_once_and_lists_the_changes(scan_window, monkeypatch):
    """User rule: no second question after the first - the leave question already says what changes."""
    window, folder = scan_window
    asked: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda title, text, **kw: asked.append(text) or True)
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda title, text, options, **kw: asked.append(text) or "apply")
    window._scan_go_page(1)
    window._scan_toggle_delete()

    window._leave_scan_workshop()
    settle(window)

    assert len(asked) == 1 and "Geändert werden die PDFs von: Anna" in asked[0]
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 3"]
    assert window._scan_session is None


def _wait_for_image(window, seconds: float = 10.0) -> None:
    """The Superseite loads its rasters in slices; wait until the overlay image is on the canvas."""
    import time

    canvas = window._scan_view.canvas
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        settle(window, 30)
        if any(canvas.type(item) == "image" for item in canvas.find_all()) and window._scan_view.pending_render is None:
            return
    raise AssertionError("Superseite wurde nicht geladen")


def test_superpage_overlays_everyone_and_edits_all(scan_window):
    window, _folder = scan_window
    session, view = window._scan_session, window._scan_view
    window._scan_rotate_key(1)  # Anna's own correction first
    window._toggle_scan_superpage()
    _wait_for_image(window)
    assert session.superpage and view.superpage_button.cget("text") == "Einzelseite"
    assert view.info_var.get().startswith("Superseite · Seite 1/3 · 2 Person(en)")
    assert len(view.page_tree.get_children()) == 3 and view.page_tree.item(view.page_tree.get_children()[0])["values"][1] == "2×"

    window._scan_rotate_key(1)
    settle(window, 200)
    step = window._scan_rotation_step_deg
    assert session.states["a.pdf"].edit_for(1).rotation_deg == pytest.approx(2 * step)
    assert session.states["b.pdf"].edit_for(1).rotation_deg == pytest.approx(step)
    assert view.degree_var.get() == "" and "verschieden" in view.degree_hint_var.get()

    window._flush_scan_degree()  # field left empty while values differ: nothing changes
    assert session.states["a.pdf"].edit_for(1).rotation_deg == pytest.approx(2 * step)
    view.degree_var.set("1")
    window._flush_scan_degree()
    settle(window, 200)
    assert session.target_common(lambda edit: edit.rotation_deg) == 1.0 and view.degree_var.get() == "1"

    window._scan_go_page(1)
    window._scan_move_page(1)  # Ben has no page 3
    assert "nicht jede Person" in window._status_var.get() and session.states["a.pdf"].order == [1, 2, 3]

    window._toggle_scan_superpage()
    settle(window, 150)
    assert not session.superpage and view.info_var.get().startswith("Anna")


def _recognise_two_grundseiten(window):
    """Give both persons Grundseiten 1 and 2 (their pages 1 and 2), as the Auto-Justierung would; Anna's page 3 is none."""
    plans = {
        "a.pdf": AutoPagePlan(order=[1, 2, 3], edits={}, slot_of={1: 1, 2: 2}, notes={}),
        "b.pdf": AutoPagePlan(order=[1, 2], edits={}, slot_of={1: 1, 2: 2}, notes={}),
    }
    window._scan_session.apply_auto_plan(plans, 2)
    window._render_scan_workshop()
    settle(window)


def test_grundseite_edits_reach_everyone_until_the_page_is_uncoupled(scan_window):
    window, folder = scan_window
    view = window._scan_view
    assert view.slot_dropdown.keys == ()  # nothing recognised yet
    _recognise_two_grundseiten(window)
    session = window._scan_session
    assert view.slot_dropdown.selected_key == 1 and "GS 1 · gilt für 2 Personen" in view.info_var.get()

    window._scan_move_page(1)
    assert session.states["a.pdf"].order == [2, 1, 3] and session.states["b.pdf"].order == [2, 1]
    assert view.slot_dropdown.selected_key == 1 and "GS 2 · gilt für 2 Personen" in view.info_var.get()  # same Grundseite, new number

    dropdown = view.slot_dropdown
    combobox_selection.set_index(dropdown.widget, dropdown.keys.index(0), notify=True)
    settle(window)
    assert "keiner Grundseite" in window._status_var.get() and dropdown.selected_key == 0
    window._scan_rotate_key(1)
    assert session.states["a.pdf"].edit_for(1).rotation_deg and not session.states["b.pdf"].edit_for(1).rotation_deg

    assert window._apply_scan_workshop()  # the assignment survives applying, with the new page numbers
    assert pdf_texts(folder / "b.pdf") == ["B 2", "B 1"]
    assert window._scan_session.slot_of == {"a.pdf": {1: 2, MissingPage(2): 1}, "b.pdf": {1: 2, 2: 1}}
    assert window._current_exam.students[0].missing_pages == (2,)  # the uncoupled page left a gap and stands behind it


def test_the_status_line_says_why_an_extra_sheet_stays_behind_the_exam_pages(scan_window):
    window, _folder = scan_window
    _recognise_two_grundseiten(window)
    window._scan_go_page(2)
    window._scan_move_page(-1)
    assert window._scan_session.states["a.pdf"].order == [1, 2, 3] and "Klausurseiten stehen immer vor" in window._status_var.get()


@FOCUS_ONLY
def test_alt_0_restores_the_position_and_ctrl_0_only_the_zoom(scan_window):
    window, _folder = scan_window
    canvas, view, session = window._scan_view.canvas, window._scan_view, window._scan_session
    window._scan_rotate_key(1)
    window._scan_shift_key(1, 1)
    window._on_ctrl_plus_key(None)
    canvas.focus_force()
    settle(window)
    canvas.event_generate("<Control-Key-0>")
    settle(window)
    assert view.zoom_percent == 100 and session.current_edit.rotation_deg and session.current_edit.is_shifted
    canvas.event_generate("<Alt-Key-0>")
    settle(window)
    assert not session.changed_pdfs() and view.degree_var.get() == "0"
