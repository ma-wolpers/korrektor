"""Real-Tk checks of the frames on the Zuschnitt page: click, move, Alt, Entf, saving without Enter, undo/redo (fixture `step2_window`)."""

from __future__ import annotations

import pytest
from tk_test_support import ALT, click_at, draw_box, settle


def _undo(window) -> None:
    assert window._controller.undo()
    settle(window)


def _redo(window) -> None:
    assert window._controller.redo()
    settle(window)


def _outlines(window) -> list[str]:
    """``region:<id>``/``draft:<id>`` of every frame drawn on the page."""
    canvas = window._reading_canvas
    return [
        canvas.gettags(item)[1]
        for item in canvas.find_withtag("region")
        if canvas.type(item) == "rectangle" and canvas.itemcget(item, "outline")  # not the click band, not the caption
    ]


def test_drawing_and_deleting_a_draft_are_undo_steps_that_keep_its_text(step2_window):
    """Strg+Z removes the drawn frame, Strg+Y brings it back with the text typed for it; same for deleting."""
    window = step2_window
    draw_box(window, (20, 20), (120, 90))
    draft = window._draft_regions[window._selected_region_id]
    window._quick_tasks_var.set("1A")

    _undo(window)
    assert not window._draft_regions and _outlines(window) == [] and window._selected_region_id is None
    _redo(window)
    assert _outlines(window) == [f"draft:{draft.draft_id}"]
    window._select_region_by_id(draft.draft_id)
    assert window._quick_tasks_var.get() == "1A"

    window._delete_selected_region()
    assert not window._draft_regions
    _undo(window)
    assert window._draft_regions == {draft.draft_id: draft} and draft.typed_text == "1A"


def test_saving_a_draft_is_one_step_for_region_and_draft(step2_window):
    """Strg+Z after saving: region gone, draft with its text back; Strg+Y the other way round."""
    window = step2_window
    draw_box(window, (20, 20), (120, 90))
    draft_id = window._selected_region_id
    window._quick_tasks_var.set("1A")
    assert window._commit_reading_fields_if_possible()
    region_id = window._selected_region_id
    assert _outlines(window) == [f"region:{region_id}"]

    _undo(window)
    assert _outlines(window) == [f"draft:{draft_id}"] and window._draft_regions[draft_id].typed_text == "1A"
    _redo(window)
    assert _outlines(window) == [f"region:{region_id}"] and not window._draft_regions


def test_closing_the_exam_drops_draft_steps_and_undoing_a_save_then_creates_no_draft(step2_window, monkeypatch):
    """Discarded drafts leave no dead steps; the saved region's step stays and touches only the file."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **k: True)
    draw_box(window, (20, 20), (120, 90))
    window._quick_tasks_var.set("1A")
    assert window._commit_reading_fields_if_possible()
    draw_box(window, (200, 200), (300, 300))
    assert window._controller.undo_label().startswith("Bereich gezogen: ")

    assert window._return_to_overview() is True
    assert window._controller.undo_label().startswith("Bereich gespeichert: ")
    _undo(window)
    assert not window._draft_regions


def _box(window, region_id: str) -> tuple[float, float, float, float]:
    """Box of a saved region in PDF points."""
    box = next(region.box for region in window._current_exam.regions if region.region_id == region_id)
    return box.x0, box.y0, box.x1, box.y1


def _saved_region(window, start=(100, 100), end=(220, 220), tasks="1A") -> str:
    """Draw and save a region; returns its id."""
    draw_box(window, start, end)
    window._quick_tasks_var.set(tasks)
    assert window._commit_reading_fields_if_possible()
    settle(window)  # the list reports its selection with a delay
    return window._selected_region_id


def test_a_click_on_a_frame_focuses_its_field_and_saves_the_previous_one(step2_window, monkeypatch):
    """The cursor goes into the clicked frame's task field; what was typed for the other frame is saved."""
    window = step2_window
    first = _saved_region(window)
    second = _saved_region(window, (300, 100), (420, 220))
    focused: list[str] = []
    monkeypatch.setattr(window, "_focus_reading_task_input", lambda: focused.append(window._selected_region_id))
    window._quick_tasks_var.set("1A; 1B")  # typed for the second one, no Enter

    click_at(window, 105, 160)
    assert focused == [first] and window._quick_tasks_var.get() == "1A:2"
    assert next(r for r in window._current_exam.regions if r.region_id == second).task_codes == ["1A", "1B"]


def test_a_rejected_input_keeps_the_selection_and_drops_a_newly_drawn_frame(step2_window, monkeypatch):
    """Invalid text: one message, the old frame stays selected - for a click on another frame and for drawing one."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    errors: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **_: errors.append(text))
    _saved_region(window)
    second = _saved_region(window, (300, 100), (420, 220))
    window._quick_tasks_var.set("4a-")

    click_at(window, 105, 160)
    assert len(errors) == 1 and window._selected_region_id == second
    draw_box(window, (100, 240), (200, 300))
    assert len(errors) == 2 and window._selected_region_id == second and not window._draft_regions
    assert window._quick_tasks_var.get() == "4a-"
    window._select_region_by_id(second)


@pytest.mark.parametrize("zoom_steps", [0, 5])
def test_dragging_the_band_moves_the_frame_by_the_same_distance_on_the_page(step2_window, zoom_steps):
    """Same distance in PDF points at every zoom level, size and tasks unchanged, one undo step named after the action."""
    window = step2_window
    region = _saved_region(window)
    try:
        for _ in range(zoom_steps):
            window._on_ctrl_plus_key(None)
        settle(window)
        window._reading_canvas.xview_moveto(0)
        window._reading_canvas.yview_moveto(0)
        x0, y0, x1, y1 = before = _box(window, region)
        px, py = int(x0 / window._x_factor), int(y0 / window._y_factor)
        draw_box(window, (px + 6, py + 40), (px + 36, py + 60))
        dx, dy = 30 * window._x_factor, 20 * window._y_factor
        assert _box(window, region) == pytest.approx((x0 + dx, y0 + dy, x1 + dx, y1 + dy))
        assert window._selected_region_id == region and not window._draft_regions
        assert window._controller.undo_label().startswith("Bereich verschoben: ")

        _undo(window)
        assert _box(window, region) == pytest.approx(before)
        _redo(window)
        assert _box(window, region)[0] == pytest.approx(x0 + dx)
    finally:
        window._reset_reading_zoom()
        settle(window)


def test_a_moved_frame_stays_on_the_page_and_a_tiny_drag_is_a_click(step2_window):
    """Far beyond the corner the frame stops at the page edge; under 5 px nothing moves and no step is made."""
    window = step2_window
    region = _saved_region(window)
    before, step = _box(window, region), window.deps.undo_history.peek_undo_action()
    draw_box(window, (105, 160), (108, 163))
    assert _box(window, region) == before and window.deps.undo_history.peek_undo_action() is step

    draw_box(window, (105, 160), (-900, -900))
    x0, y0, x1, y1 = _box(window, region)
    assert (x0, y0) == pytest.approx((0, 0)) and (x1, y1) == pytest.approx((before[2] - before[0], before[3] - before[1]))


def test_moving_a_draft_keeps_its_typed_text_and_a_changed_field_of_a_region_is_saved_first(step2_window):
    window = step2_window
    draw_box(window, (100, 100), (220, 220))
    draft = window._draft_regions[window._selected_region_id]
    old = draft.box
    window._quick_tasks_var.set("1A")
    draw_box(window, (105, 160), (135, 160))
    assert window._draft_regions == {draft.draft_id: draft} and draft.box[0] > old[0] and window._quick_tasks_var.get() == "1A"
    _undo(window)
    assert draft.box == old and window._quick_tasks_var.get() == "1A"

    assert window._commit_reading_fields_if_possible()
    region = window._selected_region_id
    window._quick_tasks_var.set("1A; 1B")
    draw_box(window, (105, 160), (135, 160))
    moved = next(r for r in window._current_exam.regions if r.region_id == region)
    assert moved.task_codes == ["1A", "1B"] and moved.box.x0 > old[0]


def test_alt_and_redraw_draw_on_the_band_instead_of_moving(step2_window):
    """Alt + drag on the band draws a new frame; with "Bereich neu ziehen" armed the drawn box replaces the old one."""
    window = step2_window
    region = _saved_region(window)
    before = _box(window, region)
    draw_box(window, (105, 160), (180, 260), state=ALT)
    assert len(window._draft_regions) == 1 and _box(window, region) == before
    window._delete_selected_region()

    window._select_region_by_id(region)
    window._arm_redraw_selected_region()
    draw_box(window, (105, 160), (180, 260))
    assert not window._draft_regions
    assert _box(window, region) == pytest.approx(window._canvas_box_to_pdf(105, 160, 180, 260), abs=3)
    assert window._controller.undo_label().startswith("Bereich neu gezogen: ")


def test_a_cancelled_move_puts_the_frame_back(step2_window):
    """Window loses focus while dragging: the frame is drawn where it was, no step, the release does nothing."""
    window = step2_window
    region = _saved_region(window)
    step = window.deps.undo_history.peek_undo_action()
    canvas = window._reading_canvas
    canvas.event_generate("<ButtonPress-1>", x=105, y=160)
    canvas.event_generate("<B1-Motion>", x=205, y=260)
    outline = next(i for i in canvas.find_withtag(f"region:{region}") if not canvas.itemcget(i, "stipple"))
    assert canvas.coords(outline)[0] == pytest.approx(200, abs=1)
    window._on_canvas_drag_cancel(None)
    canvas.event_generate("<ButtonRelease-1>", x=205, y=260)
    settle(window)
    outline = next(i for i in canvas.find_withtag(f"region:{region}") if not canvas.itemcget(i, "stipple"))
    assert canvas.coords(outline)[0] == pytest.approx(100, abs=1)
    assert window.deps.undo_history.peek_undo_action() is step


@pytest.mark.parametrize("moving", [False, True])
def test_a_mouse_that_drops_out_for_a_moment_makes_one_drag(step2_window, moving):
    """Button up and down again within the bridge: one frame drawn or moved once, one undo step (user wish, Bluetooth mouse)."""
    window = step2_window
    region = _saved_region(window) if moving else None
    steps = len(window.deps.undo_history._undo_stack)
    canvas, start = window._reading_canvas, ((105, 160) if moving else (240, 100))
    for sequence, dx, time in (
        ("<ButtonPress-1>", 0, 1000), ("<B1-Motion>", 20, 1010), ("<ButtonRelease-1>", 20, 1020),
        ("<ButtonPress-1>", 24, 1100), ("<B1-Motion>", 40, 1110), ("<ButtonRelease-1>", 40, 1120),
        ("<ButtonPress-1>", 44, 1250), ("<B1-Motion>", 60, 1260), ("<ButtonRelease-1>", 60, 1270),
    ):
        canvas.event_generate(sequence, x=start[0] + dx, y=start[1] + dx, time=time)
    settle(window, 330)
    assert len(window.deps.undo_history._undo_stack) == steps + 1
    if moving:
        assert not window._draft_regions and _box(window, region)[0] == pytest.approx(160 * window._x_factor, abs=3)
    else:
        (draft,) = window._draft_regions.values()
        assert draft.box[2] - draft.box[0] == pytest.approx(60 * window._x_factor, abs=3)


def test_draw_move_save_move_delete_undoes_and_redoes_completely(step2_window):
    """The whole chain back to the start and forward again, one state per step."""
    window = step2_window

    def state():
        regions = sorted((r.region_id, tuple(r.task_codes), _box(window, r.region_id)) for r in window._current_exam.regions)
        return regions, sorted((d.draft_id, d.box) for d in window._draft_regions.values())

    states = [state()]
    draw_box(window, (100, 100), (220, 220))
    states.append(state())
    draw_box(window, (105, 160), (135, 180))
    states.append(state())
    window._quick_tasks_var.set("1A")
    assert window._commit_reading_fields_if_possible()
    states.append(state())
    draw_box(window, (135, 180), (165, 200))
    states.append(state())
    window._delete_selected_region()
    states.append(state())
    assert len({repr(item) for item in states[:-1]}) == 5 and states[-1] == states[0]

    for expected in reversed(states[:-1]):
        _undo(window)
        assert state() == expected
    for expected in states[1:]:
        _redo(window)
        assert state() == expected


@pytest.mark.parametrize("mode", ["quick", "form"])
def test_delete_in_the_task_field_deletes_the_frame_and_leaves_the_field(step2_window, monkeypatch, mode):
    """Entf deletes draft and region although text is in the field; without a region the key stays the field's own."""
    window = step2_window
    window._assignment_mode_var.set(mode)
    field = window._quick_tasks_entry if mode == "quick" else window._form_tasks_text
    try:
        draw_box(window, (100, 100), (220, 220))
        draft = window._draft_regions[window._selected_region_id]
        field.insert(0 if mode == "quick" else "1.0", "1A")
        settle(window)
        left: list[bool] = []
        monkeypatch.setattr(window.root, "focus_get", lambda: field)
        monkeypatch.setattr(window.root, "focus_set", lambda: left.append(True))
        assert window._on_reading_fields_delete(None) is not None
        assert not window._draft_regions and window._selected_region_id is None and left == [True]
        assert window._on_reading_fields_delete(None) is None

        _undo(window)
        assert window._draft_regions == {draft.draft_id: draft}
        window._select_region_by_id(draft.draft_id)
        assert window._commit_reading_fields_if_possible()
        region = window._selected_region_id
        window._on_reading_fields_delete(None)
        assert region not in [r.region_id for r in window._current_exam.regions]
        assert window._controller.undo_label().startswith("Bereich gelöscht: ")
    finally:
        monkeypatch.undo()
        window._assignment_mode_var.set("quick")


def test_a_declined_deletion_keeps_the_region_selected_and_never_saves_beside_it(step2_window, monkeypatch):
    """The question takes the focus from the field; that must not start a second save. "Nein" changes nothing."""
    from korrektor.adapters.gui import dialog_services
    from korrektor.core.domain.models import PdfAnnotation

    window = step2_window
    region = _saved_region(window)
    exam = window._current_exam
    exam.pdf_annotations.append(PdfAnnotation("m1", "Anna.pdf", 1, "symbol", "✓", "#ff0000", 130, 130, task_code="1A", region_id=region))
    window._current_exam = window.deps.exam_repository.load_exam(window.deps.exam_repository.save_exam(exam))
    window._quick_tasks_var.set("1A; 1B")
    step = window.deps.undo_history.peek_undo_action()
    asked: list[str] = []

    def decline(_title, text, **_):
        asked.append(text)
        window._quick_tasks_entry.event_generate("<FocusOut>")
        window.update()
        return False

    monkeypatch.setattr(dialog_services.messagebox, "askyesno", decline)
    window._delete_selected_region()
    assert len(asked) == 1 and window._selected_region_id == region
    assert region in [r.region_id for r in window._current_exam.regions]
    assert window.deps.undo_history.peek_undo_action() is step


def test_undo_key_in_the_task_field_takes_back_what_was_just_typed(step2_window):
    """Strg+Z works in the task field: changed text of a region is saved first and then undone; nothing loops."""
    window = step2_window
    _saved_region(window)

    class _Event:
        widget = window._quick_tasks_entry

    assert window._history_key_applies(_Event())
    window._quick_tasks_var.set("1A; 1B")
    window._run_history_step(window._controller.undo)
    settle(window)
    assert window._quick_tasks_var.get() == "1A:2" and window._controller.redo_label().startswith("Bereich gespeichert: ")
    window._run_history_step(window._controller.redo)
    settle(window)
    assert window._quick_tasks_var.get() == "1A-B:2,1?"
    for _ in range(3):  # typed change, saving, drawing
        window._run_history_step(window._controller.undo)
        settle(window)
    assert not window._draft_regions and len(window._current_exam.regions) == 2


def test_every_way_on_saves_the_region_and_a_rejected_input_stays(step2_window, monkeypatch):
    """Page, Abgabe, dropdown, step, Superseite and leaving: typed tasks are saved; invalid ones keep everything in place."""
    from korrektor.adapters.gui import dialog_services

    window = step2_window
    region = _saved_region(window)
    errors: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **_: errors.append(text))
    ways = [
        lambda: window._change_zuschnitt_page(1),
        lambda: window._change_zuschnitt_abgabe(1),
        lambda: window._pick_after_saving(window._on_reading_page_picked, 2),
        lambda: (window._superpage_var.set(True), window._on_superpage_toggle()),
        window._toggle_zuschnitt_step,
        window._leave_reading_view,
        window._return_to_overview,
    ]
    place = (window._reading_student_cursor, window._reading_page)
    for number, way in enumerate(ways, start=1):
        window._quick_tasks_var.set("4a-")
        way()
        settle(window)
        assert len(errors) == number and window._quick_tasks_var.get() == "4a-"
        assert (window._reading_student_cursor, window._reading_page) == place and window._zuschnitt_step() == "reading"
    assert window._superpage_var.get() is False

    window._quick_tasks_var.set("1A; 1B")
    window._change_zuschnitt_page(1)
    assert window._reading_page == 2
    assert next(r for r in window._current_exam.regions if r.region_id == region).task_codes == ["1A", "1B"]
