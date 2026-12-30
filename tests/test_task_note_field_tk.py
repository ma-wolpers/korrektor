"""The field "Notiz zur ganzen Aufgabe" in the correction (real Tk, synthetic exam)."""

from __future__ import annotations

from test_correction_segments_tk import correction  # noqa: F401  (fixture)

from korrektor.core.domain.task_notes import TaskNote
from bw_gui.testing.keys import press_key

CONTROL = 0x4


def _stored(window) -> dict[str, TaskNote]:
    """The notes as the file has them."""
    repository = window.deps.exam_repository
    return repository.load_exam(repository.exam_file_for_id("exam-segments")).task_notes


def test_the_note_belongs_to_the_task_and_not_to_the_person(correction):  # noqa: F811
    window, field = correction, correction._correction_note.field
    field.set("Rechenweg üben\nEinheiten")
    window._change_correction_student(1)
    assert field.get() == "Rechenweg üben\nEinheiten" and _stored(window) == {"1A": TaskNote("Rechenweg üben\nEinheiten")}
    window._cycle_correction_task(1)
    assert field.get() == ""
    window._cycle_correction_task(-1)
    assert field.get() == "Rechenweg üben\nEinheiten"


def test_one_change_is_one_undo_step_that_names_the_task(correction):  # noqa: F811
    window, field = correction, correction._correction_note.field
    steps = len(window.deps.undo_history._undo_stack)
    field.set("Rechenweg üben")
    window._correction_note.save()
    window._correction_note.save()  # focus lost once more: nothing new
    assert len(window.deps.undo_history._undo_stack) == steps + 1
    assert window._controller.undoable_steps(1)[0][1] == "Notiz zur Aufgabe gespeichert (1A)"
    window._menu_undo()
    assert field.get() == "" and _stored(window) == {}
    window._menu_redo()
    assert field.get() == "Rechenweg üben"
    field.set("")
    window._correction_note.save()
    assert _stored(window) == {} and "entfernt" in window._status_var.get()


def test_the_box_is_stored_at_once_and_waits_for_a_text(correction):  # noqa: F811
    window, note = correction, correction._correction_note
    note.for_class_box.invoke()
    assert _stored(window) == {} and note._for_class_var.get()
    note.field.set("Gut gemacht")
    note.save()
    assert _stored(window) == {"1A": TaskNote("Gut gemacht", True)}
    note.for_class_box.invoke()
    assert _stored(window) == {"1A": TaskNote("Gut gemacht", False)}


def test_ctrl_enter_and_escape_save_and_leave_only_the_field(correction, monkeypatch):  # noqa: F811
    window, note = correction, correction._correction_note
    left = []
    monkeypatch.setattr(note, "_leave", lambda: left.append(note.field.get()))
    note.field.set("eins")
    assert press_key(note.field.text, "Return", state=CONTROL)
    note.field.set("zwei")
    assert press_key(note.field.text, "Escape")
    assert left == ["eins", "zwei"] and _stored(window)["1A"].text == "zwei" and window._correction_mode_active


def test_a_failed_save_keeps_the_text_and_the_exam_as_it_was(correction, monkeypatch):  # noqa: F811
    window, note = correction, correction._correction_note
    monkeypatch.setattr(window._controller, "_save_exam_guarded", lambda _exam: None)
    note.field.set("Rechenweg")
    assert note.save() is False
    assert note.field.get() == "Rechenweg" and window._current_exam.task_notes == {}
    monkeypatch.undo()
    assert note.save() is True and _stored(window)["1A"].text == "Rechenweg"
