"""Real-Tk test: Strg+Z/Strg+Y inside the Scan-Werkstatt (synthetic data only).

The keys go through the real shortcut binder (`_press`), but without the OS
focus, so these tests also run in the normal suite.
"""

from __future__ import annotations

import pytest
from test_scan_workshop_tk import scan_window  # noqa: F401
from tk_test_support import pdf_texts, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.scan_workshop_history import ScanEditSnapshot
from korrektor.adapters.undo import HistoryAction
from bw_gui.contracts.events import EventResult
from bw_gui.contracts.key_event import KeyEvent
from bw_gui.contracts.key_spec import KeySpec


@pytest.fixture
def workshop(scan_window, monkeypatch):  # noqa: F811
    """``(window, folder, asked, answers)``: questions are recorded and answered with ``answers["yes"]``."""
    window, folder = scan_window
    asked: list[str] = []
    answers = {"yes": True}
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda _title, text, **_k: asked.append(text) or answers["yes"])
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda title, text, **_k: pytest.fail(f"{title}: {text}"))
    yield window, folder, asked, answers
    answers["yes"] = True


def _press(window, notation: str, widget=None) -> EventResult | None:
    """What the binder does with a key on ``widget`` (default: the page canvas); ``None`` if the key is left to the widget."""
    widget = widget or window._scan_view.canvas
    spec = KeySpec.parse(notation)
    binder = window._shortcut_binder
    [(definition, handler, applies_when)] = [entry for entry in binder._entries if spec in entry[0].keys]
    event = KeyEvent(key=None, text=None, modifiers=None, widget=widget)
    if not binder.registry.evaluate_runtime(definition, binder.build_context(widget))[0] or not applies_when(event):
        return None
    result = handler(event)
    settle(window)
    return result


def test_the_step_before_the_werkstatt_is_out_of_reach(workshop):
    """The reported bug: a new exam starts in the Werkstatt, and Strg+Z undid creating it."""
    window, folder, asked, _answers = workshop
    undone: list[str] = []
    window.deps.undo_history.push(HistoryAction("Klausur angelegt", lambda: undone.append("x"), lambda: None, context="lifecycle"))
    window._scan_rotate_key(1)
    session = window._scan_session

    assert _press(window, "Ctrl+Z") is EventResult.HANDLED  # the rotation
    assert not session.changed_pdfs() and window._status_var.get() == "Rückgängig: Drehung"
    assert _press(window, "Ctrl+Z") is EventResult.HANDLED  # nothing left
    assert window._status_var.get() == "Nichts zum Rückgängigmachen in der Scan-Werkstatt"
    assert undone == [] and asked == []
    assert window._active_view == "scan_workshop" and window._scan_session is session and (folder / "a.pdf").exists()

    window._leave_scan_workshop()
    assert window._controller.undo_label() == "Klausur angelegt"  # there it still works
    window._start_scan_workshop()


def test_steps_go_back_and_forth_and_show_their_page(workshop):
    window, _folder, asked, _answers = workshop
    session, view = window._scan_session, window._scan_view
    window._scan_go_page(1)
    window._scan_toggle_delete()
    window._scan_go_student(1)
    window._scan_shift_key(1, 0)
    after = ScanEditSnapshot.of(session)

    _press(window, "Ctrl+Z")
    _press(window, "Ctrl+Z")
    assert not session.changed_pdfs() and view.pending_var.get() == "Keine offenen Änderungen"
    assert "Anna" in view.info_var.get() and "Seite 2/3" in view.info_var.get()
    _press(window, "Ctrl+Y")
    _press(window, "Ctrl+Y")
    assert ScanEditSnapshot.of(session) == after and "Ben" in view.info_var.get() and asked == []


def test_verwerfen_can_be_taken_back(workshop):
    window, _folder, _asked, _answers = workshop
    window._scan_rotate_key(1)
    window._discard_scan_workshop()
    assert not window._scan_session.changed_pdfs()
    _press(window, "Ctrl+Z")
    assert window._scan_session.changed_pdfs() == ["a.pdf"]


def test_uebernehmen_is_undone_only_after_asking(workshop):
    window, folder, asked, answers = workshop
    window._scan_move_page(1)
    assert window._apply_scan_workshop()
    asked.clear()
    applied = ["A 2", "A 1", "A 3"]

    answers["yes"] = False
    _press(window, "Ctrl+Z")
    assert len(asked) == 1 and "Scan-Werkstatt: 1 PDF(s) geändert" in asked[0] and pdf_texts(folder / "a.pdf") == applied
    answers["yes"] = True
    _press(window, "Ctrl+Z")
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"] and window._active_view == "scan_workshop"

    window._scan_rotate_key(1)  # pending work: redoing the apply would drop it
    asked.clear()
    _press(window, "Ctrl+Y")
    assert asked == [] and window._scan_session.changed_pdfs() == ["a.pdf"] and pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"]
    _press(window, "Ctrl+Z")
    window._scan_session.history = type(window._scan_session.history)()  # drop the redo of the rotation
    _press(window, "Ctrl+Y")
    assert len(asked) == 1 and pdf_texts(folder / "a.pdf") == applied


def test_the_apply_of_another_exam_is_out_of_reach(workshop):
    window, _folder, asked, _answers = workshop
    window.deps.undo_history.push(HistoryAction("Fremd", lambda: pytest.fail("fremde Klausur"), lambda: None, scan_exam_id="andere"))
    assert not window._controller.can_undo()
    _press(window, "Ctrl+Z")
    assert asked == []


def test_keys_in_the_fields(workshop):
    window, _folder, _asked, _answers = workshop
    session, view = window._scan_session, window._scan_view
    window._scan_rotate_key(1)
    step = session.current_edit.rotation_deg
    view.degree_var.set("7")
    window._on_scan_degree_typed()  # typed, still waiting for its delay
    _press(window, "Ctrl+Z", view.degree_entry)
    assert session.current_edit.rotation_deg == step and view.degree_var.get() == f"{step:g}"
    _press(window, "Ctrl+Z", view.shift_entries[0])
    assert not session.changed_pdfs()

    window._scan_rotate_key(1)
    assert _press(window, "Ctrl+Z", window._task_code_entry) is None  # every other text field keeps the key
    assert session.changed_pdfs() == ["a.pdf"]


def test_leaving_a_field_untouched_is_no_step(workshop):
    window, _folder, _asked, _answers = workshop
    session = window._scan_session
    session.rotate_by(1.23456789)  # like the Auto-Justierung: more digits than the fields show
    session.shift_by(1.23456789, 9.87654321)
    window._render_scan_workshop()
    before, label = ScanEditSnapshot.of(session), session.history.peek_undo_action()
    window._flush_scan_degree()
    window._flush_scan_shift()
    assert ScanEditSnapshot.of(session) == before and session.history.peek_undo_action() is label


def test_menu_names_the_werkstatt_step_and_the_superpage_button_follows(workshop):
    window, _folder, _asked, _answers = workshop
    view = window._scan_view
    window._toggle_scan_superpage()
    window._scan_rotate_key(1)
    settle(window, 300)
    window._toggle_scan_superpage()
    assert view.superpage_button.cget("text") == "Superseite"
    assert window._menu_items_edit()[0].label == "Rückgängig: Drehung (Strg+Z)"
    window._menu_undo()
    assert window._scan_session.superpage and view.superpage_button.cget("text") == "Einzelseite"
    assert window._menu_items_edit()[1].label == "Wiederholen: Drehung (Strg+Y)"
    settle(window, 300)
    window._toggle_scan_superpage()


def test_nothing_is_undone_while_the_auto_correction_runs(workshop, monkeypatch):
    window, _folder, _asked, _answers = workshop
    window._scan_rotate_key(1)
    with monkeypatch.context() as running:
        running.setattr(window, "_scan_auto_run", object())
        _press(window, "Ctrl+Z")
    assert window._scan_session.changed_pdfs() == ["a.pdf"] and "Auto-Justierung läuft" in window._status_var.get()
