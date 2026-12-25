"""Keyboard focus after a navigation dropdown closed: the arrow keys turn pages again (synthetic data only).

Regression (user report 2026-12-25): picking the entry that was already selected left
the focus on the combobox. ←/→ then did nothing, ↓ opened the list again, and the next
↓ + Enter gave the page to the neighbouring Grundseite.
"""

from __future__ import annotations

import pytest
from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from test_scan_workshop_tk import _recognise_two_grundseiten, scan_window  # noqa: F401  (fixture)
from tk_test_support import FOCUS_ONLY, settle


def _press(window, key: str) -> None:
    """Send ``key`` to whatever has the keyboard focus, the open list included (tkinter has no widget for it)."""
    tcl = window.root.tk
    tcl.call("event", "generate", tcl.call("focus"), f"<{key}>")
    settle(window)


def _open_list(window, dropdown) -> None:
    """Open the dropdown's list like a click does; skip without the OS keyboard focus."""
    tcl = window.root.tk
    window.root.focus_force()
    settle(window)
    dropdown.widget.focus_set()
    tcl.call("ttk::combobox::Post", dropdown.widget)
    settle(window)
    if "popdown" not in str(tcl.call("focus")):
        pytest.skip("no OS keyboard focus available")


@FOCUS_ONLY
@pytest.mark.parametrize("closing_key", ["Return", "Escape"])
def test_arrows_and_entf_work_after_closing_the_grundseite_list_without_a_change(scan_window, closing_key):  # noqa: F811
    window, _folder = scan_window
    _recognise_two_grundseiten(window)
    session, dropdown = window._scan_session, window._scan_view.slot_dropdown
    before = {pdf: dict(slots) for pdf, slots in session.slot_of.items()}

    _open_list(window, dropdown)
    _press(window, closing_key)
    _press(window, "Down")
    assert session.position == 2 and session.slot_of == before
    _press(window, "Right")
    assert session.student_index == 1

    pages = list(session.current_state.order)
    _press(window, "Insert")
    assert session.shows_missing_page()
    _press(window, "Delete")
    assert session.current_state.order == pages


@FOCUS_ONLY
def test_arrows_work_after_picking_another_grundseite(scan_window):  # noqa: F811
    window, _folder = scan_window
    _recognise_two_grundseiten(window)
    session = window._scan_session
    _open_list(window, window._scan_view.slot_dropdown)
    _press(window, "Down")
    _press(window, "Return")
    assert session.slot_of["a.pdf"] == {1: 2}
    _press(window, "Down")
    assert session.position == 2 and session.slot_of["a.pdf"] == {1: 2}


@FOCUS_ONLY
def test_a_dropdown_reached_with_tab_keeps_the_focus(scan_window):  # noqa: F811
    window, _folder = scan_window
    _recognise_two_grundseiten(window)
    widget = window._scan_view.slot_dropdown.widget
    window.root.focus_force()
    settle(window)
    widget.focus_set()
    settle(window)
    assert window.root.focus_get() is widget


@FOCUS_ONLY
def test_correction_same_person_returns_to_the_window_another_one_to_the_points_field(correction):  # noqa: F811
    window = correction
    dropdown = window._correction_student_dropdown
    _open_list(window, dropdown)
    _press(window, "Return")
    assert str(window.root.focus_get()) == "."  # the window itself
    _open_list(window, dropdown)
    _press(window, "Down")
    _press(window, "Return")
    assert dropdown.selected_key == "ben" and window.root.focus_get() is not dropdown.widget
