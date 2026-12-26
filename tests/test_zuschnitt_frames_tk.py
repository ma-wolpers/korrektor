"""Real-Tk checks of the frames on the Zuschnitt page: undo/redo of open drafts (fixture `step2_window`)."""

from __future__ import annotations

from tk_test_support import draw_box, settle


def _undo(window) -> None:
    assert window._controller.undo()
    settle(window)


def _redo(window) -> None:
    assert window._controller.redo()
    settle(window)


def _outlines(window) -> list[str]:
    """``region:<id>``/``draft:<id>`` of every frame drawn on the page."""
    canvas = window._reading_canvas
    return [canvas.gettags(item)[1] for item in canvas.find_withtag("region") if not canvas.itemcget(item, "stipple")]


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
