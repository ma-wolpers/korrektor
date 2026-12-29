"""Enter in the correction: save, finish, next person (real key events, synthetic exam, shared window)."""

from __future__ import annotations

import pytest
from test_correction_expectations_tk import linked_correction  # noqa: F401  (fixture)
from test_correction_navigation_tk import _pick, _saved
from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from tk_test_support import settle

from bw_gui.testing.keys import press_key
from korrektor.adapters.gui import ui_intent_controller_scoring


@pytest.fixture
def window(correction):  # noqa: F811
    """Task 1A, Anna is shown; the switch is on again afterwards (the window is shared)."""
    yield correction
    correction._enter_goes_on_var.set(True)
    correction._change_settings(correction_enter_goes_on=True)


def _enter(window, points: str | None = None) -> None:
    """Type ``points`` and press Enter in the field; ``None`` presses it on the page."""
    if points is None:
        press_key(window._correction_canvas, "Return")
    else:
        window._correction_points_var.set(points)
        press_key(window._correction_points_entry, "Return")
    settle(window)


def _shown(window) -> str:
    return window._current_correction_student().student_id


def _finished(window) -> list[str]:
    return sorted(item.student_id for item in window._current_exam.person_task_completions if item.task_code == "1A" and item.is_finished)


def test_enter_saves_finishes_and_shows_the_next_person_as_one_step(window):
    steps = len(window.deps.undo_history.newest())
    _enter(window, "2")
    assert (_shown(window), _finished(window), _saved(window, "anna", "1A")[0]) == ("ben", ["anna"], "2.00")
    assert len(window.deps.undo_history.newest()) == steps + 1
    assert window._controller.undo_label() == "Punkte gesetzt und fertig (Anna, 1A)"

    assert window._controller.undo()
    assert (_shown(window), _finished(window), _saved(window, "anna", "1A")[0]) == ("anna", [], None)
    assert window._controller.redo()
    assert (_finished(window), _saved(window, "anna", "1A")[0]) == (["anna"], "2.00")


def test_without_points_or_with_rejected_ones_everything_stays(window, monkeypatch):
    told = []
    monkeypatch.setattr(ui_intent_controller_scoring.messagebox, "showerror", lambda title, text: told.append(title))
    _enter(window, "")
    assert (_shown(window), _finished(window)) == ("anna", []) and "erst Punkte eintragen" in window._status_var.get()
    _enter(window, "99")
    assert (_shown(window), _finished(window), told) == ("anna", [], ["Punkte nicht gespeichert"])
    window._correction_points_var.set("")


def test_it_also_works_on_the_page_and_finished_people_are_passed_over(window):
    window._correction_points_var.set("1")
    _enter(window)
    assert _shown(window) == "ben"
    _pick(window._correction_student_dropdown, "anna")
    _enter(window)  # Anna is finished: nothing to save, on to the next one
    assert (_shown(window), _finished(window)) == ("ben", ["anna"])


def test_the_round_ends_when_everybody_is_finished(window):
    everybody = window._correction_region_student_ids()
    for _ in everybody:
        _enter(window, "1")
    last = _shown(window)
    assert _finished(window) == sorted(everybody) and "bei allen fertig" in window._status_var.get()
    _enter(window)
    assert _shown(window) == last and "bei allen fertig" in window._status_var.get()


def test_switched_off_enter_only_saves_and_escape_always_does(window):
    window._enter_goes_on_switch.invoke()
    assert window.deps.settings_repository.load().correction_enter_goes_on is False
    _enter(window, "1")
    assert (_shown(window), _finished(window), _saved(window, "anna", "1A")[0]) == ("anna", [], "1.00")
    _enter(window)
    assert _shown(window) == "anna"
    window._enter_goes_on_switch.invoke()
    window._correction_points_var.set("2")
    press_key(window._correction_points_entry, "Escape")
    assert (_shown(window), _finished(window), _saved(window, "anna", "1A")[0]) == ("anna", [], "2.00")


def test_in_the_abhakeliste_the_ticks_count(linked_correction):  # noqa: F811
    window = linked_correction
    window._scoring_mode_switch.invoke()
    settle(window)
    first = _shown(window)
    _enter(window)
    assert _shown(window) == first and "erst abhaken" in window._status_var.get()
    window._expectation_boxes[1].box.invoke()
    window._expectation_boxes[1].box.focus_set()
    press_key(window._expectation_boxes[1].box, "Return")
    settle(window)
    assert first in _finished(window)
