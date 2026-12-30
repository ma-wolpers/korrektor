"""Real-Tk check of the Supersymbol filter "Nach": points or one expectation of the Abhakeliste (synthetic exam and catalog)."""

from __future__ import annotations

import pytest
from catalog_fixtures import catalog_data
from test_correction_expectations_tk import _close, _open_linked, _with_deductions
from tk_test_support import settle

from korrektor.adapters.gui import dialog_services
from bw_gui.testing.keys import press_key

_WHOLE = "Aufgabe 1 gesamt (1A-B)"
_LABELS = ("Punkte", "1. Schleife: wiederhole fortlaufend", "2. Bedingung genannt", "3. Je Fehler", "4. Lernhilfe genutzt")


@pytest.fixture
def checklist(korrektor_window, tmp_path, monkeypatch):
    """1A (2 P) with two boxes, "je Fehler" (counted, number 3) and a Lernhilfe (number 4); Anna and Ben.

    The chosen tool belongs to the window and outlives an exam on purpose; the Supersymbol only places symbols,
    so the check tool is chosen here instead of relying on what an earlier test left (e.g. the text tool).
    """
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    _open_linked(korrektor_window, tmp_path, _with_deductions(catalog_data()))
    korrektor_window._set_correction_marker_tool("check")
    yield korrektor_window
    _close(korrektor_window)


def _shown_parts(window) -> list[str]:
    return [name for name, widget in window._supersymbol_condition_parts.items() if widget.winfo_manager()]


def _choose(window, label: str) -> None:
    window._supersymbol_criterion_var.set(label)
    window._apply_supersymbol_criterion(prefill=True)


def _matches(window) -> list[str]:
    """Start the filter, return who matched, and leave the preview again."""
    window._start_supersymbol_filter()
    settle(window)
    matched = list(window._supersymbol_matched_student_ids)
    window._cancel_supersymbol_filter()
    return matched


def test_nach_appears_only_with_the_abhakeliste_on_a_single_task(checklist):
    window = checklist
    assert window._supersymbol_criterion_row.winfo_manager() == ""  # points mode: the filter looks as before
    assert window._supersymbol_criterion_var.get() == "Punkte" and _shown_parts(window) == ["points_label", "operator", "value"]

    window._scoring_mode_switch.invoke()
    settle(window)
    assert window._supersymbol_criterion_row.winfo_manager() == "pack"
    assert tuple(window._supersymbol_criterion_combo["values"]) == _LABELS

    _choose(window, "2. Bedingung genannt")
    assert _shown_parts(window) == ["tick_state"] and window._supersymbol_tick_state_var.get() == "abgehakt"
    _choose(window, "3. Je Fehler")
    assert _shown_parts(window) == ["operator", "value", "times_label"]
    assert (window._supersymbol_operator_var.get(), window._supersymbol_value_var.get()) == ("≥", "1")
    _choose(window, "4. Lernhilfe genutzt")  # one-off deduction: a box, not a counter
    assert _shown_parts(window) == ["tick_state"]

    window._supersymbol_scope_var.set(_WHOLE)  # no expectations for a whole task
    window._on_supersymbol_scope_changed(None)
    assert window._supersymbol_criterion_row.winfo_manager() == ""
    assert window._supersymbol_criterion_var.get() == "Punkte" and window._supersymbol_value_var.get() == "3"

    window._supersymbol_scope_var.set("1A")
    window._on_supersymbol_scope_changed(None)
    _choose(window, "3. Je Fehler")
    window._supersymbol_value_var.set("2")
    assert press_key(window._correction_canvas, "1", char="1")
    settle(window)
    assert window._controller.undo()  # Strg+Z redraws the task: choice and typed value survive
    settle(window)
    assert window._supersymbol_criterion_var.get() == "3. Je Fehler" and window._supersymbol_value_var.get() == "2"
    window._supersymbol_value_var.set("7")
    window._scoring_mode_switch.invoke()  # Abhakeliste off: no expectations any more, back to the points
    settle(window)
    assert window._supersymbol_value_var.get() == "2"  # prefilled again: the maximum of 1A
    assert window._supersymbol_criterion_var.get() == "Punkte" and _shown_parts(window)[0] == "points_label"
    assert window._supersymbol_criterion_row.winfo_manager() == ""


def test_filter_by_tick_state_and_by_count(checklist, monkeypatch):
    window = checklist
    errors: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **k: errors.append(title))
    window._scoring_mode_switch.invoke()
    settle(window)
    for key in "133":  # Anna: 1 ticked, two mistakes
        assert press_key(window._correction_canvas, key, char=key)
        settle(window)
    window._change_correction_student(1)
    settle(window)
    assert press_key(window._correction_canvas, "2", char="2")  # Ben: only 2
    settle(window)
    assert window._current_exam.expectation_ticks == {"anna": {"1A": [0, 2, 2]}, "ben": {"1A": [1]}}

    _choose(window, "1. Schleife: wiederhole fortlaufend")
    assert _matches(window) == ["anna"]
    window._supersymbol_tick_state_var.set("nicht abgehakt")
    assert _matches(window) == ["ben"]

    _choose(window, "3. Je Fehler")  # prefilled "≥ 1"
    assert _matches(window) == ["anna"]
    window._supersymbol_operator_var.set("=")
    window._supersymbol_value_var.set("0")
    assert _matches(window) == ["ben"]
    window._supersymbol_operator_var.set(">")
    window._supersymbol_value_var.set("2")  # nobody has more than two: hard stop, no preview
    window._start_supersymbol_filter()
    assert errors == ["Kein Treffer"] and not window._supersymbol_filter_active

    window._supersymbol_value_var.set("1,5")
    window._start_supersymbol_filter()
    assert errors[-1] == "Ungültige Anzahl" and not window._supersymbol_filter_active

    _choose(window, "Punkte")  # the points filter is unchanged: Anna 1 − 2 × 0,5 = 0 P, Ben 1 P
    window._supersymbol_operator_var.set("<")
    window._supersymbol_value_var.set("1")
    assert _matches(window) == ["anna"]
