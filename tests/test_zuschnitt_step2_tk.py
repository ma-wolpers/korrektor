"""Real-Tk checks of Zuschnitt Schritt 2 "Einzelseiten" (fixture `step2_window`)."""

from __future__ import annotations

import pytest
from tk_test_support import click_at, draw_box, settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.models import UnscoredPage


def _editor(window) -> str:
    return window._quick_tasks_var.get()


def test_step_titles_walk_and_for_all_switch_spares_pages_with_region(step2_window):
    window = step2_window
    assert window._reading_mode_title_var.get() == "Zuschnitt · Schritt 1: Superseiten"

    window._toggle_zuschnitt_step()
    settle(window)
    assert window._reading_mode_title_var.get() == "Zuschnitt · Schritt 2: Einzelseiten"
    assert window._extra_sequence == [(0, 1), (1, 1)]
    assert "Seite 1 bei allen ohne Bewertung (1 mit Bereich" in str(window._unscored_all_switch.cget("text"))

    window._unscored_all_switch.invoke()
    settle(window)
    assert window._current_exam.unscored_pages == [UnscoredPage("Anna.pdf", 1)]
    assert [r.region_id for r in window._current_exam.regions if r.student_pdf] == ["x-ben"]

    window._toggle_current_page_unscored()
    settle(window)
    assert window._current_exam.unscored_pages == []
    window._toggle_zuschnitt_step()
    settle(window)
    assert window._reading_mode_title_var.get().startswith("Zuschnitt · Schritt 1")


def test_draw_einzelseiten_region_and_tick_an_existing_task(step2_window):
    window = step2_window
    window._toggle_zuschnitt_step()
    settle(window, 150)
    draw_box(window, (20, 20), (120, 90))
    assert window._selected_region_kind == "draft"

    window._task_check_boxes["1B"].invoke()  # the tick saves, no Enter
    settle(window)
    assert _editor(window) == "1B:1?"
    regions = [r for r in window._current_exam.regions if r.student_pdf == "Anna.pdf"]
    assert len(regions) == 1 and regions[0].page_number == 1 and regions[0].task_codes == ["1B"]
    assert regions[0].region_id == window._selected_region_id and not window._draft_regions
    assert window._task_check_vars["1B"].get() is True and window._task_check_vars["1A"].get() is False


def test_a_tick_saves_at_once_and_never_loses_typed_input(step2_window, monkeypatch):
    """A1: a tick adds/removes only its code and saves; new codes with points, bonus marks and invalid text survive."""
    window = step2_window
    window._toggle_zuschnitt_step()
    settle(window, 150)
    draw_box(window, (20, 20), (120, 90))

    def saved() -> list[str]:
        region = next((r for r in window._current_exam.regions if r.region_id == window._selected_region_id), None)
        return region.task_codes if region else []

    window._quick_tasks_var.set("7a:2")
    window._task_check_boxes["1A"].invoke()  # new code 7A stays
    settle(window)
    assert _editor(window) == "1A:2; 7A:2" and saved() == ["1A", "7A"] and not window._draft_regions
    window._quick_tasks_var.set("1B:1?; 7A:2")
    window._sync_task_checklist_from_editor()  # as after a key
    window._task_check_boxes["1A"].invoke()  # a typed bonus marker stays
    settle(window)
    assert _editor(window) == "1A-B:2,1?; 7A:2" and saved() == ["1A", "1B", "7A"]
    assert window._task_check_boxes["1B"].cget("text") == "1B (1 P., Bonus)"
    window._task_check_boxes["1A"].invoke()  # untick 1A
    settle(window)
    assert _editor(window) == "1B:1?; 7A:2" and saved() == ["1B", "7A"]
    assert window._controller.undo()
    settle(window)
    assert saved() == ["1A", "1B", "7A"] and window._task_check_vars["1A"].get() is True

    with monkeypatch.context() as patch:  # saving rejected or declined: tick and text go back
        patch.setattr(window._controller, "upsert_region_immediate", lambda **_: None)
        window._task_check_boxes["1A"].invoke()
        settle(window)
        assert _editor(window) == "1A-B:2,1?; 7A:2" and window._task_check_vars["1A"].get() is True

    window._quick_tasks_var.set("4a-")  # invalid: ticking is rejected, text untouched
    before = window._task_check_vars["1A"].get()
    window._task_check_boxes["1A"].invoke()
    settle(window)
    assert _editor(window) == "4a-" and window._task_check_vars["1A"].get() is before
    assert "korrigieren" in window._task_checklist_hint_var.get()
    window._select_region_by_id(window._selected_region_id)


def test_unticking_the_last_task_waits_for_the_next_tick(step2_window):
    """A region needs a task: the empty state is neither saved nor a message; the next tick saves the exchange."""
    window = step2_window
    window._toggle_zuschnitt_step()
    settle(window, 150)
    draw_box(window, (20, 20), (120, 90))
    window._task_check_boxes["1A"].invoke()
    settle(window)
    region_id, step = window._selected_region_id, window.deps.undo_history.peek_undo_action()

    window._task_check_boxes["1A"].invoke()
    settle(window)
    assert _editor(window) == "" and window.deps.undo_history.peek_undo_action() is step
    assert "Mindestens eine Aufgabe" in window._task_checklist_hint_var.get()
    window._task_check_boxes["1B"].invoke()
    settle(window)
    assert next(r for r in window._current_exam.regions if r.region_id == region_id).task_codes == ["1B"]


def test_a_whole_task_ticks_its_subtasks_and_is_saved_as_them(step2_window):
    """``1`` (no task 1, but 1A and 1B) stands for both subtasks - in the checklist and when saving."""
    window = step2_window
    window._toggle_zuschnitt_step()
    settle(window, 150)
    window._draft_regions.clear()
    draw_box(window, (20, 20), (120, 90))

    window._quick_tasks_var.set("1")
    window._sync_task_checklist_from_editor()
    assert window._task_check_vars["1A"].get() is True and window._task_check_vars["1B"].get() is True
    window._task_check_boxes["1B"].invoke()  # unticking a subtask rewrites the whole task as the rest
    assert _editor(window) == "1A:2"

    window._quick_tasks_var.set("1")
    window._commit_reading_fields_if_possible()
    settle(window)
    regions = [r for r in window._current_exam.regions if r.student_pdf == "Anna.pdf"]
    assert len(regions) == 1 and regions[0].task_codes == ["1A", "1B"]


def test_invalid_task_input_reports_one_error_per_commit(step2_window, monkeypatch):
    """A rejected input shows its error once, although the dialog steals the editor's focus.

    The fake dialog generates the editor's <FocusOut> like the real modal one
    (Tk keeps serving events while it is open); before the fix that nested
    focus loss committed again and stacked a second error, and Enter's
    ``focus_set`` afterwards a third. Enter keeps the focus in the field.
    """
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    entry = window._quick_tasks_entry
    errors: list[str] = []

    def fake_showerror(title, text, **_):
        errors.append(text)
        entry.event_generate("<FocusOut>")
        window.update()

    monkeypatch.setattr(dialog_services.messagebox, "showerror", fake_showerror)
    focus_calls: list[bool] = []
    monkeypatch.setattr(window.root, "focus_set", lambda: focus_calls.append(True))
    window._select_region_by_id("r2")
    settle(window)

    window._quick_tasks_var.set("4a-")
    window._on_reading_fields_commit(None)  # Enter
    settle(window)
    assert len(errors) == 1 and focus_calls == []

    errors.clear()
    entry.event_generate("<FocusOut>")  # leaving the field
    settle(window)
    assert len(errors) == 1
    assert _editor(window) == "4a-" and not window._reading_commit_guard.running


def test_checklist_follows_the_exam_after_undo_and_redo(step2_window, monkeypatch):
    """The checklist offers exactly ``exam.tasks``, also after Strg+Z/Strg+Y (formerly stale: removed tasks stayed)."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    window._select_region_by_id("r2")
    window._quick_tasks_var.set("1A; 1B; 7a:2")
    assert window._commit_reading_fields_if_possible()
    window._toggle_zuschnitt_step()
    settle(window, 150)

    def offered_matches_exam() -> bool:
        return list(window._task_check_vars) == [task.code for task in window._current_exam.tasks]

    assert "7A" in window._task_check_vars and offered_matches_exam()
    assert window._controller.undo()
    settle(window)
    assert "7A" not in window._task_check_vars and offered_matches_exam()
    assert window._controller.redo()
    settle(window)
    assert "7A" in window._task_check_vars and offered_matches_exam()


def test_undo_shows_the_restored_tasks_in_the_editor_and_on_the_page(step2_window, monkeypatch):
    """After Strg+Z the selected region stays selected with its old tasks; leaving the field then adds no step."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: True)
    window._select_region_by_id("r2")
    before = _editor(window)
    window._quick_tasks_var.set("1A; 1B; 7a:2")
    assert window._commit_reading_fields_if_possible() and "7A" in _editor(window)

    assert window._controller.undo()
    settle(window)
    assert window._selected_region_id == "r2" and _editor(window) == before
    assert window._commit_reading_fields_if_possible() and window._controller.can_redo()


def test_undo_of_a_superseiten_region_updates_the_walk_of_step_two(step2_window):
    """Undoing a Superseiten-Bereich in Schritt 2 brings its page back into the walk."""
    window = step2_window
    draw_box(window, (20, 20), (120, 90))
    window._quick_tasks_var.set("1A")
    assert window._commit_reading_fields_if_possible()  # page 1 now has a Superseiten-Bereich, so has page 2
    window._extra_all_pages_var.set(False)
    window._toggle_zuschnitt_step()
    settle(window, 150)
    assert window._extra_sequence == [(0, 1), (0, 2), (1, 1), (1, 2)]  # nothing uncovered: all pages

    window._on_extra_all_pages_switch(True)
    window._extra_all_pages_var.set(False)
    assert window._controller.undo()
    settle(window)
    assert window._extra_sequence == [(0, 1), (1, 1)]


def test_all_pages_switch_walks_superseiten_pages_and_shows_them_grey(step2_window):
    window = step2_window
    window._toggle_zuschnitt_step()
    settle(window, 150)

    window._on_extra_all_pages_switch(True)
    settle(window, 150)
    assert window._extra_sequence == [(0, 1), (0, 2), (1, 1), (1, 2)]
    window._change_extra_page(1)  # Anna, page 2 (Superseiten-Bereich A)
    settle(window, 150)
    canvas = window._reading_canvas
    captions = [canvas.itemcget(item, "text") for item in canvas.find_withtag("superseite") if canvas.type(item) == "text"]
    shared = [region for region in window._current_exam.regions if not region.student_pdf and region.page_number == 2]
    assert captions == [f"{region.assigned_area_codes[0].upper()} · {window._region_caption(region)} (Superseite)" for region in shared]
    assert shared[0].task_codes[0] in captions[0]
    assert "Superseite" in window._reading_info_var.get()
    assert str(window._unscored_switch.cget("state")) == "disabled"
    window._on_extra_all_pages_switch(False)


def test_page_change_keeps_the_scroll_height_in_both_steps(step2_window):
    """User rule: switching pages keeps the scroll position on the page (Schritt 1 and Schritt 2)."""
    window = step2_window
    canvas = window._reading_canvas

    def scroll_and_turn(turn) -> None:
        canvas.yview_moveto(0.25)
        window.update()
        scrolled = canvas.yview()[0]
        assert scrolled > 0, "the page must overflow the canvas for this check"
        turn()
        settle(window, 150)
        assert canvas.yview()[0] == pytest.approx(scrolled)

    scroll_and_turn(lambda: window._change_reading_page(1))
    window._superpage_var.set(True)
    window._on_superpage_toggle()
    settle(window, 150)
    scroll_and_turn(lambda: window._change_reading_page(-1))
    window._superpage_var.set(False)
    window._on_superpage_toggle()
    window._toggle_zuschnitt_step()
    settle(window, 150)
    scroll_and_turn(lambda: window._change_extra_page(1))


def test_an_empty_draft_stays_open_without_a_message(step2_window):
    """Leaving the task field right after drawing (next box, Escape, page) no longer shows "Ungültige Eingabe"."""
    window = step2_window
    draw_box(window, (20, 20), (120, 90))
    draft_id = window._selected_region_id
    assert window._selected_region_kind == "draft"

    window._quick_tasks_entry.event_generate("<FocusOut>")
    settle(window)
    assert window._commit_reading_fields_if_possible() is True  # an empty editor is no error
    assert list(window._draft_regions) == [draft_id]
    assert "Bereich bleibt offen" in window._status_var.get()


def test_finish_is_refused_while_drafts_are_open_and_lists_them(step2_window, monkeypatch):
    """One error names every open draft (Superseite and Einzelseite); once all have tasks, finishing works."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **_: errors.append((title, text)))
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: True)
    draw_box(window, (20, 20), (120, 90))
    super_id = window._selected_region_id
    super_label = window._draft_regions[super_id].area_codes[0]
    window._toggle_zuschnitt_step()
    settle(window, 150)
    draw_box(window, (200, 20), (300, 90))
    single_label = window._draft_regions[window._selected_region_id].area_codes[0]

    window._finish_reading_mode()
    settle(window)
    assert len(errors) == 1 and errors[0][0] == "Zuschnitt nicht abgeschlossen"
    assert f"Superseite S. 1: Bereich {super_label}" in errors[0][1]
    assert f"Einzelseite Anna, S. 1: Bereich {single_label}" in errors[0][1]
    assert not window._current_exam.is_reading_complete

    window._quick_tasks_var.set("1A")  # typed, not yet committed: "abschließen" commits the selected draft first
    del window._draft_regions[super_id]  # deleted instead (its list is Schritt 1)
    window._finish_reading_mode()
    settle(window)
    assert len(errors) == 1 and not window._draft_regions
    assert window._current_exam.is_reading_complete


@pytest.mark.parametrize("reason", ["declined", "conflict"])
def test_an_unfinished_zuschnitt_stays_in_the_reading_view(step2_window, monkeypatch, reason):
    """"Nein" to missing Superseiten and a save conflict both leave the reading view open and the exam unfinished."""
    from korrektor.core.domain.validation import ExamConflictError

    window = step2_window
    questions: list[str] = []
    errors: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda title, text, **_: questions.append(text) or reason != "declined")
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **_: errors.append(text))
    if reason == "conflict":

        def refuse(_exam):
            raise ExamConflictError("Konflikt")

        monkeypatch.setattr(window.deps.exam_repository, "save_exam", refuse)
    info = window._reading_info_var.get()

    window._finish_reading_mode()
    settle(window)

    assert len(questions) == 1 and "Standardseiten: 1." in questions[0]
    assert errors == (["Konflikt"] if reason == "conflict" else [])
    assert window._reading_active and window._reading_canvas.winfo_ismapped()
    assert window._reading_info_var.get() == info
    assert not window._current_exam.is_reading_complete


def test_redraw_moves_a_draft_and_keeps_its_typed_tasks(step2_window, monkeypatch):
    """"Bereich neu ziehen" also works for a draft: same id and label, new box, the typed text stays; one undo step."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    errors: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **_: errors.append(text))
    draw_box(window, (20, 20), (120, 90))
    draft_id = window._selected_region_id
    label = window._draft_regions[draft_id].area_codes
    old_box = window._draft_regions[draft_id].box
    window._quick_tasks_var.set("1A")

    window._arm_redraw_selected_region()
    draw_box(window, (200, 200), (300, 300))
    settle(window)
    assert list(window._draft_regions) == [draft_id] and window._selected_region_id == draft_id
    draft = window._draft_regions[draft_id]
    assert draft.box != old_box and draft.box[0] > old_box[0] and draft.area_codes == label
    assert window._quick_tasks_var.get() == "1A" and errors == []
    new_box = draft.box
    assert window._controller.undo()
    assert draft.box == old_box and window._quick_tasks_var.get() == "1A"
    assert window._controller.redo()
    assert draft.box == new_box and window._quick_tasks_var.get() == "1A"


def _add_draft(window, draft_id: str, student_pdf: str, page: int, label: str) -> None:
    from korrektor.adapters.gui.main_window_types import DraftRegion

    window._draft_regions[draft_id] = DraftRegion(draft_id, student_pdf, page, (10.0, 10.0, 90.0, 90.0), [label])


def test_leaving_with_open_drafts_asks_and_no_keeps_everything(step2_window, monkeypatch):
    """Back to the overview (menu, button, Escape) asks about open drafts; "Nein" stays, "Ja" discards them."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    questions: list[str] = []
    answer = {"value": False}
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda title, text, **_: questions.append(text) or answer["value"])
    _add_draft(window, "d1", "", 1, "Q")

    assert window._return_to_overview() is False
    assert window._current_exam is not None and list(window._draft_regions) == ["d1"]
    assert "Superseite S. 1: Bereich Q" in questions[0]

    answer["value"] = True
    assert window._return_to_overview() is True
    assert window._current_exam is None and not window._draft_regions


def test_escape_to_overview_writes_pending_pdfs_and_asks_about_drafts(step2_window, monkeypatch):
    """Escape from the detail view takes the one way back: drafts are asked about and the PDF flush sees the exam."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    window._leave_reading_view()
    settle(window)
    flushed_with_exam: list[bool] = []
    monkeypatch.setattr(window, "_flush_pending_pdfs", lambda: flushed_with_exam.append(window._current_exam is not None))
    monkeypatch.setattr(window.root, "focus_get", lambda: None)
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: False)
    _add_draft(window, "d1", "", 1, "Q")

    window._on_escape(None)
    assert window._current_exam is not None and flushed_with_exam == []

    window._draft_regions.clear()
    window._on_escape(None)
    assert window._current_exam is None and flushed_with_exam == [True]


def test_closing_the_program_with_open_drafts_can_be_cancelled(step2_window, monkeypatch):
    """``on_close`` returns ``False`` on "Nein" (bw-gui then keeps the window) and skips the PDF flush."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    closed: list[bool] = []
    monkeypatch.setattr(window, "_on_main_window_close", lambda: closed.append(True) or True)
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: False)
    _add_draft(window, "d1", "Ben.pdf", 2, "Q")
    assert window._on_close_requested() is False and closed == []

    window._draft_regions.clear()
    assert window._on_close_requested() is True and closed == [True]


def test_reloading_the_same_exam_keeps_drafts_that_still_fit(step2_window):
    """Undo/redo of a lifecycle step reopens the exam: drafts stay, only one on a page that is gone is dropped."""
    window = step2_window
    _add_draft(window, "keep", "Anna.pdf", 2, "Q")
    _add_draft(window, "drop", "Anna.pdf", 3, "R")  # Anna has only 2 pages

    window.sync_current_exam_from_repository()
    settle(window)
    assert list(window._draft_regions) == ["keep"]
    assert "1 offene(r) Bereich(e)" in window._status_var.get()


def test_the_click_band_selects_a_frame_and_its_middle_stays_free(step2_window):
    """A click 5 px inside the edge (within the 1 cm band) selects the frame; a click in the middle does not."""
    window = step2_window
    draw_box(window, (20, 20), (220, 220))
    first = window._selected_region_id
    draw_box(window, (300, 20), (400, 120))
    second = window._selected_region_id
    band_items = [item for item in window._reading_canvas.find_withtag(f"draft:{first}") if window._reading_canvas.itemcget(item, "stipple")]
    assert len(band_items) == 4

    click_at(window, 120, 120)  # middle of the first frame
    assert window._selected_region_id == second and len(window._draft_regions) == 2
    click_at(window, 25, 120)  # 5 px inside its left edge
    assert window._selected_region_id == first


def test_selecting_and_saving_never_renders_the_page_again(step2_window, monkeypatch):
    """The page image stays while only frames change (a Superseite takes seconds to render)."""
    window = step2_window
    draw_box(window, (20, 20), (120, 90))
    rendered: list[bool] = []
    monkeypatch.setattr(window, "_show_reading_page", lambda *args: rendered.append(True))
    window._quick_tasks_var.set("1A")
    assert window._commit_reading_fields_if_possible()
    region_id = window._selected_region_id
    settle(window)
    canvas = window._reading_canvas
    assert canvas.find_withtag(f"region:{region_id}") and len(canvas.find_withtag("region")) == 7  # outline + 4 band strips + caption on white
    window._delete_selected_region()
    settle(window)
    assert not canvas.find_withtag("region") and rendered == []


def test_zoom_keeps_the_middle_the_regions_and_the_level_in_both_steps(step2_window):
    """Strg++ enlarges page and frames together around the middle; boxes stay in PDF points; Schritt 2 keeps the level."""
    window = step2_window
    canvas = window._reading_canvas
    try:
        draw_box(window, (100, 100), (220, 220))
        draft = window._draft_regions[window._selected_region_id]
        box, width, requested = draft.box, window._render_photo.width(), canvas.cget("width")
        canvas.yview_moveto(0.2)
        middle = canvas.canvasy(canvas.winfo_height() / 2) * window._y_factor

        for _ in range(10):
            window._on_ctrl_plus_key(None)
        settle(window)
        assert window._reading_zoom_info_var.get() == "200\u00a0%"
        assert window._render_photo.width() == pytest.approx(2 * width, abs=2) and canvas.cget("width") == requested
        assert canvas.canvasy(canvas.winfo_height() / 2) * window._y_factor == pytest.approx(middle, abs=3)
        outline = next(i for i in canvas.find_withtag("region") if not canvas.itemcget(i, "stipple"))
        assert draft.box == box and canvas.coords(outline) == pytest.approx([200, 200, 440, 440], abs=3)

        window._toggle_zuschnitt_step()
        settle(window, 150)
        assert window._render_photo.width() == pytest.approx(2 * width, abs=2)
        window._on_ctrl_zero_key(None)
        settle(window)
        assert window._reading_zoom_percent == 100 and window._render_photo.width() == width
    finally:
        window._reset_reading_zoom()
        settle(window)


def test_a_fast_wheel_turn_renders_the_superseite_once(step2_window, monkeypatch):
    """Three notches in a row are one rendering (`IdleRenderScheduler`)."""
    window = step2_window
    window._superpage_var.set(True)
    window._on_superpage_toggle()
    settle(window)
    shown: list[bool] = []
    show = window._show_reading_page
    monkeypatch.setattr(window, "_show_reading_page", lambda *args: (shown.append(True), show(*args)))
    try:
        for _ in range(3):
            window._change_reading_zoom(10)
        settle(window)
        assert shown == [True] and window._reading_zoom_percent == 130
    finally:
        window._reset_reading_zoom()
        settle(window)
        window._superpage_var.set(False)
        window._on_superpage_toggle()


def _click_region_row(window, region_id: str) -> None:
    """Click the region list row of ``region_id`` like the mouse (the list takes the focus from the task field)."""
    tree = window._regions_tree
    row = next(row for row, (_kind, item_id) in window._region_tree_rows.items() if item_id == region_id)
    x, y, _width, height = tree.bbox(row)
    for sequence in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>"):
        tree.event_generate(sequence, x=x + 5, y=y + height // 2)
    settle(window)


def test_a_rejected_draft_input_comes_back_when_the_draft_is_selected_again(step2_window, monkeypatch):
    """Leaving a draft via the list with invalid text: one error, the other row is selected, the text stays with its draft.

    Tk reports leaving the field before the selection changes, so the commit
    still targets the first draft; before the fix its text was gone after
    the switch because the draft never kept it.
    """
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    errors: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **_: errors.append(text))
    draw_box(window, (20, 20), (120, 90))
    first = window._selected_region_id
    draw_box(window, (200, 200), (300, 300))
    second = window._selected_region_id
    window._select_region_by_id(first)
    window._quick_tasks_entry.focus_force()
    settle(window)
    window._quick_tasks_var.set("4a-")

    _click_region_row(window, second)
    assert len(errors) == 1 and window._selected_region_id == second and _editor(window) == ""
    _click_region_row(window, first)
    assert window._selected_region_id == first and _editor(window) == "4a-"
    assert set(window._draft_regions) == {first, second}


def test_typing_and_drawing_the_next_box_saves_the_first_without_enter(step2_window):
    """Drawing another box does not take the focus from the field, yet what was typed (keys, no Enter) is saved."""
    window = step2_window
    draw_box(window, (20, 20), (120, 90))
    first = window._selected_region_id
    entry = window._quick_tasks_entry
    entry.focus_force()
    settle(window)
    for char in "1A":
        entry.event_generate("<KeyPress>", keysym=char, keycode=ord(char))
    settle(window)
    assert _editor(window) == "1A" and window._draft_regions[first].typed_text == "1A"

    draw_box(window, (200, 200), (300, 300))
    assert list(window._draft_regions) == [window._selected_region_id] != [first] and _editor(window) == ""
    saved = window._current_exam.regions[-1]
    assert saved.page_number == 1 and saved.student_pdf == "" and saved.task_codes == ["1A"]


def test_form_mode_text_stays_with_its_draft_and_shows_on_one_line_in_the_quick_entry(step2_window):
    """Formular-Modus: one task per line is kept as typed; the quick entry and the list show it on one line."""
    window = step2_window
    window._assignment_mode_var.set("form")
    try:
        draw_box(window, (200, 200), (300, 300))
        other = window._selected_region_id
        draw_box(window, (20, 20), (120, 90))
        first = window._selected_region_id
        window._form_tasks_text.insert("1.0", "1A\n1B")
        settle(window)
        window._select_region_by_id(other)
        assert window._draft_regions[first].typed_text == "1A\n1B"

        window._refresh_region_editor()
        row = next(row for row, (_kind, item_id) in window._region_tree_rows.items() if item_id == first)
        assert window._regions_tree.set(row, "tasks") == "1A; 1B"
        window._select_region_by_id(first)
        assert window._form_tasks_text.get("1.0", "end-1c") == "1A\n1B" and _editor(window) == "1A; 1B"
    finally:
        window._assignment_mode_var.set("quick")


def test_a_row_clicked_while_the_field_is_saved_stays_the_selected_one(step2_window):
    """The click selects its row before the field reports losing the focus; saving rebuilds the list and must keep that row."""
    window = step2_window
    draw_box(window, (20, 20), (120, 90))
    window._quick_tasks_entry.focus_force()
    settle(window)
    window._quick_tasks_var.set("1A")
    _click_region_row(window, "r2")
    assert window._selected_region_id == "r2" and not window._draft_regions
    assert window._current_exam.regions[-1].task_codes == ["1A"]


def test_a_letter_without_task_number_stays_open_until_the_number_is_there(step2_window, monkeypatch):
    """"C" says which subtask, not of which task: no error, the draft waits; "C:2" still creates a task called C."""
    window = step2_window
    errors = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, message, **_k: errors.append(title))
    window._toggle_zuschnitt_step()
    settle(window, 150)
    draw_box(window, (20, 20), (120, 90))

    window._show_task_text_in_editor("C")
    assert window._commit_reading_fields_if_possible() and not errors
    assert [draft.typed_text for draft in window._draft_regions.values()] == ["C"]
    assert "Aufgabennummer fehlt bei C" in window._status_var.get()

    window._show_task_text_in_editor("C:2")
    assert window._commit_reading_fields_if_possible() and not errors
    assert not window._draft_regions and window._current_exam.regions[-1].task_codes == ["C"]
