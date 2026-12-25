"""Scan-Werkstatt: undo steps of the pending edits (`scan_workshop_history`), without Tk."""

from __future__ import annotations

import pytest
from test_scan_workshop_core import _plan, _student, _with_slots

from korrektor.adapters.gui.scan_workshop_history import ScanEditSnapshot
from korrektor.adapters.gui.scan_workshop_session import ScanWorkshopSession
from korrektor.infrastructure.pdf.page_editing import PageEdit

EDITS = {
    "rotate_by": lambda session: session.rotate_by(2.5),
    "rotate_quarter": lambda session: session.rotate_quarter(1),
    "set_rotation": lambda session: session.set_rotation(4.0),
    "shift_by": lambda session: session.shift_by(5.0, -3.0),
    "set_offset": lambda session: session.set_offset(7.0, None),
    "reset_position": lambda session: session.reset_position(),
    "move_page": lambda session: session.move_page(1),
    "toggle_delete": lambda session: session.toggle_delete(),
    "insert_missing": lambda session: session.insert_missing(),
    "assign_slot": lambda session: session.assign_slot(None),
    "apply_auto_plan": lambda session: session.apply_auto_plan({"a.pdf": _plan([4, 3, 2, 1], notes={1: "unsicher"})}, 0),
    "discard": lambda session: session.discard(),
}
"""Every way to change the pending edits."""


def _fresh_steps(session: ScanWorkshopSession) -> ScanWorkshopSession:
    """Forget the steps that only prepared the session."""
    session.history = type(session.history)()
    return session


@pytest.mark.parametrize("name", EDITS)
def test_every_edit_is_exactly_one_step_that_goes_back_and_forth(name):
    session = _fresh_steps(_with_slots())  # page shown: rotated, Grundseite 1 of three persons
    before = ScanEditSnapshot.of(session)
    EDITS[name](session)
    after = ScanEditSnapshot.of(session)
    assert after != before

    for _ in range(2):  # the snapshots survive being used
        assert session.history.undo().context == "scan_edits"
        assert ScanEditSnapshot.of(session) == before and not session.history.can_undo()
        assert session.history.redo() is not None
        assert ScanEditSnapshot.of(session) == after and not session.history.can_redo()


@pytest.mark.parametrize("name", ["rotate_by", "set_offset", "move_page", "toggle_delete"])
def test_a_superpage_edit_of_everyone_is_one_step(name):
    session = ScanWorkshopSession([_student("a.pdf", 3), _student("b.pdf", 3)])
    session.set_superpage(True)
    EDITS[name](session)
    assert session.changed_pdfs() == ["a.pdf", "b.pdf"]
    session.history.undo()
    assert session.changed_pdfs() == [] and session.superpage and not session.history.can_undo()


def test_what_changes_nothing_is_no_step():
    session = ScanWorkshopSession([_student("a.pdf", 2), _student("b.pdf", 2, stats=True)])
    session.go_page(1)
    session.set_crosshair(0.1, 0.2)
    session.set_superpage(True)
    session.set_superpage(False)
    session.move_page(1)  # already the last page
    session.reset_position()  # nothing to reset
    session.discard()
    session.go_student(1)  # locked
    for name in ("rotate_by", "toggle_delete", "insert_missing", "move_page"):
        EDITS[name](session)
    with pytest.raises(ValueError):
        session.apply_auto_plan({"a.pdf": _plan([1, 1])}, 0)
    assert not session.history.can_undo()


def test_undo_and_redo_show_the_page_they_change():
    session = ScanWorkshopSession([_student("a.pdf", 3), _student("b.pdf", 3)])
    session.go_page(2)
    session.move_page(-1)  # a: page 3 to position 2
    session.go_student(1)
    session.go_page(-1)
    session.set_superpage(True)
    session.history.undo()
    assert (session.current_pdf, session.position, session.superpage) == ("a.pdf", 3, False)
    session.go_student(1)
    session.history.redo()
    assert (session.current_pdf, session.position) == ("a.pdf", 2)


def test_steps_go_back_one_by_one_and_a_new_edit_drops_the_redo():
    session = ScanWorkshopSession([_student("a.pdf", 2)])
    session.rotate_by(1.0)
    session.rotate_by(1.0)
    session.shift_by(3.0, 0.0)
    session.history.undo()
    session.history.undo()
    assert session.current_edit == PageEdit(rotation_deg=1.0)
    session.toggle_delete()
    assert not session.history.can_redo()
    session.history.undo()
    session.history.undo()
    assert not session.changed_pdfs()
