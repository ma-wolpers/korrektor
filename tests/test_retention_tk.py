"""Löschfristen in the real main window: hint, dialog, review, deletion, settings (invented exam)."""

from __future__ import annotations

from datetime import date

import pytest
from anonymization_fixtures import DUE, FOREIGN_FILE, build_exam_folder, traces
from bw_gui.dialogs import RETENTION_KEYS, RetentionDecision
from bw_gui.files import FileLockedError
from tk_test_support import settle

from korrektor.adapters.gui import exam_review_window, main_window_retention as module, ui_intent_controller_exam_storage as storage_module


class _Clock(date):
    """"Today" of the window: the exam's course ends with 2026/27."""

    @classmethod
    def today(cls):
        return DUE


def _forget_exams(app):
    """Unregister every exam: the window is shared by the whole run, others leave theirs behind."""
    registry = app.deps.exam_repository.registry
    for entry in list(registry.entries()):
        registry.unregister(entry)


@pytest.fixture
def window(korrektor_window, tmp_path, monkeypatch):
    """Overview with exactly one exam, which is due."""
    app = korrektor_window
    monkeypatch.setattr(module, "date", _Clock)
    deps = app.deps
    _forget_exams(app)
    app._close_shortcut_runtime_debug_dialog()  # a destroyed one from another test would break the settings
    exam_file = build_exam_folder((deps.exam_repository, deps.score_repository, deps.pdf_mark_state_repository), tmp_path)
    app._return_to_overview(ask=False)
    app._controller.refresh_exam_overview()
    app.exam_file = exam_file
    yield app
    _forget_exams(app)
    deps.retention_ledger_repository.save(type(deps.retention_ledger_repository.load())())
    app._retention = {}
    app._controller.refresh_exam_overview()


@pytest.fixture
def review(monkeypatch):
    """The review window opened by the run."""
    opened = []

    class _Recorded(exam_review_window.ExamReview):
        def __init__(self, *args, **kwargs):
            opened.append(self)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(module, "ExamReview", _Recorded)
    return opened


def _answer(monkeypatch, decide):
    """Replace the dialog; ``decide`` gets the items and returns the decision."""
    shown = []

    def ask(_self, _title, items, *, check_deferral, notice, parent):
        shown.append((items, notice))
        return decide(items, check_deferral)

    monkeypatch.setattr(module.RetentionDialogService, "ask", ask)
    return shown


def _delete_all(items, _check):
    return RetentionDecision(delete=tuple(item.key for item in items if item.can_delete))


def _wait_for(app, condition):
    """Process events until ``condition`` holds."""
    for _ in range(200):
        if condition():
            return
        settle(app, 50)
    raise AssertionError("nicht fertig geworden")


def _ready_review(app, review):
    """Run the menu entry and wait for the prepared pages."""
    app._menu_retention()
    _wait_for(app, lambda: review and review[0].staged is not None)
    return review[0]


def test_whole_way_from_hint_to_deleted_originals(window, review, monkeypatch):
    app, folder = window, window.exam_file.parent
    warnings = []
    monkeypatch.setattr(module.messagebox, "showwarning", lambda _t, text, **_k: warnings.append(text))
    assert "1 fällig" in app.retention_hint_var.get() and app.retention_hint_label.winfo_manager()
    app._annotation_clipboard = {"content": "Annika"}
    app._controller._record_history_action(description="alt", undo=lambda: None, redo=lambda: None)
    shown = _answer(monkeypatch, _delete_all)

    window_review = _ready_review(app, review)
    ((item,), notice), = shown
    assert item.label == "KA 1 gr6 (Mat gr6 26-2)" and item.state == "fällig seit 11.09.2027" and "Handschrift" in notice
    texts = [child.cget("text") for child in window_review.texts.content.winfo_children()]
    assert "Kommentar zu 1A (Annika): Prima, [Name]!" in texts and "Bitte Rechenweg zeigen." in texts
    assert window_review.delete_button.instate(["disabled"])
    window_review.delete()
    assert (folder / "Annika_Testmann.pdf").exists(), "erst nach dem letzten Blatt"
    for _ in window_review._sheets:
        window_review.go(1)
        assert window_review.preview.image_label.cget("image")
    assert window_review.info_var.get() == "4 von 4: Bereich auf eigenen Seiten"
    assert window_review.delete_button.instate(["!disabled"])
    window_review.delete()
    _wait_for(app, lambda: warnings)

    assert FOREIGN_FILE in warnings[0] and "1 Klausur(en)" in app._status_var.get()
    assert [hit for hit in traces(folder) if FOREIGN_FILE not in hit] == []
    assert app.retention_hint_var.get() == "" and not app.retention_hint_label.winfo_manager()
    assert not app._controller.can_undo() and app._annotation_clipboard is None
    assert [(run.program, run.count) for run in app.deps.retention_ledger_repository.load().runs] == [("Korrektor", 1)]
    row, = app._rows_by_tree_id.values()
    app._controller.open_selected_exam()
    assert row.origin.is_anonymized and app._current_exam.students[0].display_name.startswith("Arbeit ")
    app._return_to_overview(ask=False)


def _drag(app, label, start, end):
    label.event_generate("<ButtonPress-1>", x=start[0], y=start[1])
    label.event_generate("<B1-Motion>", x=start[0] + 10, y=start[1] + 10)  # leaves the click radius
    label.event_generate("<B1-Motion>", x=end[0], y=end[1])
    label.update()
    covered = label.winfo_children()[0].winfo_manager()
    label.event_generate("<ButtonRelease-1>", x=end[0], y=end[1])
    settle(app, 400)
    return covered


def test_dragging_covers_the_place_and_can_be_taken_back(window, review, monkeypatch):
    app = window
    _answer(monkeypatch, _delete_all)
    shown = _ready_review(app, review)
    shown.go(1)
    settle(app)
    tile = shown._tiles[1]
    assert shown.undo_button.instate(["disabled"])

    covered = _drag(app, shown.preview.image_label, (tile.x + 20, tile.y + 30), (tile.x + tile.width + 500, tile.y + 80))

    assert covered == "place", "die Stelle ist schon beim Ziehen weiß"
    box = tile.page.covers[-1]
    assert box.x0 == pytest.approx(20 / tile.zoom) and box.y1 == pytest.approx(80 / tile.zoom)
    assert box.x1 == pytest.approx(tile.page.size[0], abs=1), "endet am Rand der Seite, auf der es begann"
    shown.go(1)
    shown.uncover()
    assert shown._step == 1 and not shown.staged.covered and shown.undo_button.instate(["disabled"])
    shown.popup._request_close()
    settle(app)


def test_cancelling_keeps_everything_and_the_exam_stays_due(window, review, monkeypatch):
    app, folder = window, window.exam_file.parent
    _answer(monkeypatch, _delete_all)
    before = sorted(path.name for path in folder.iterdir())
    _ready_review(app, review).popup._request_close()
    settle(app)
    assert sorted(path.name for path in folder.iterdir()) == before
    assert "1 fällig" in app.retention_hint_var.get() and "nichts gelöscht" in app._status_var.get()


def test_closing_while_pages_are_prepared_stops_quietly(window, review, monkeypatch):
    app, folder = window, window.exam_file.parent
    _answer(monkeypatch, _delete_all)
    app._menu_retention()
    review[0].popup._request_close()
    settle(app, 200)
    assert review[0].staged is None and not (folder / ".korrektor_loeschung").exists()


def test_remainder_nothing_deletes_without_review(window, review, monkeypatch):
    app, folder = window, window.exam_file.parent
    monkeypatch.setattr(module.messagebox, "showwarning", lambda *_a, **_k: None)
    app._take_retention_from_payload({**app._retention_dialog_values(), "retention_remainder": "nichts"})
    shown = _answer(monkeypatch, _delete_all)
    app._menu_retention()
    assert not review and shown[0][0][0].remains == () and "Handschrift" not in shown[0][1]
    assert [path.name for path in folder.iterdir()] == [FOREIGN_FILE]


def test_postponing_silences_the_hint(window, monkeypatch):
    app = window
    until = date(2027, 12, 1)

    def decide(items, check):
        with pytest.raises(ValueError):
            check(items[0].key, DUE, "zu früh")
        return RetentionDecision(defer={items[0].key: (until, "Widerspruch läuft")})

    _answer(monkeypatch, decide)
    app._menu_retention()
    assert app.retention_hint_var.get() == "" and "1 zurückgestellt" in app._status_var.get()


def test_failed_deletion_is_reported_and_finished_later(window, review, monkeypatch):
    app, folder = window, window.exam_file.parent
    errors = []
    monkeypatch.setattr(module.messagebox, "showerror", lambda _t, text, **_k: errors.append(text))
    monkeypatch.setattr(module.messagebox, "showwarning", lambda *_a, **_k: None)
    _answer(monkeypatch, _delete_all)
    shown = _ready_review(app, review)
    for _ in shown._sheets:
        shown.go(1)
    from korrektor.infrastructure.repositories import exam_erasure

    def locked(*_args, **_kwargs):
        raise FileLockedError("Datei ist geöffnet.")

    with monkeypatch.context() as patched:
        patched.setattr(exam_erasure, "delete_file", locked)
        shown.delete()
        settle(app)
        assert "beim nächsten Start weiter" in errors[0]
        assert app._finish_interrupted_deletions() == "" and "nicht beendet" in app._retention_problem
    assert app._finish_interrupted_deletions() == "Ein unterbrochener Löschlauf wurde beendet"
    assert [hit for hit in traces(folder) if FOREIGN_FILE not in hit] == []


def test_erase_from_the_overview_asks_twice(window, monkeypatch):
    app, folder = window, window.exam_file.parent
    answers = [False, True]
    monkeypatch.setattr(storage_module.choicedialog, "askchoice", lambda *_a, **_k: "erase")
    monkeypatch.setattr(storage_module.messagebox, "askyesno", lambda *_a, **k: k["default"] == "no" and answers.pop(0))
    monkeypatch.setattr(storage_module.messagebox, "showwarning", lambda *_a, **_k: None)
    app._controller.delete_selected_exam()
    assert window.exam_file.exists()
    app._controller.open_selected_exam()
    app._controller.delete_selected_exam()
    assert [path.name for path in folder.iterdir()] == [FOREIGN_FILE]
    assert app._current_exam is None and app._rows_by_tree_id == {}


def test_settings_section_is_stored_and_bad_values_keep_the_old(window, monkeypatch):
    app = window
    assert "retention" in [section.key for section in app._build_settings_dialog_spec().sections]
    values = app._settings_dialog_values()
    assert RETENTION_KEYS <= set(values)
    app._apply_settings_dialog_payload({**values, "retention_grace_weeks": 10})
    assert app.deps.settings_repository.load().retention["retention_grace_weeks"] == 10
    assert app.retention_hint_var.get() == "", "mit zehn Wochen ist die Klausur noch nicht fällig"
    errors = []
    monkeypatch.setattr(module.messagebox, "showerror", lambda _t, text, **_k: errors.append(text))
    app._apply_settings_dialog_payload({**values, "retention_year_end": "Sommer"})
    assert errors and app._retention["retention_grace_weeks"] == 10
    with monkeypatch.context() as embedded:
        embedded.setattr(type(app), "owns_retention_settings", property(lambda _self: False), raising=False)
        assert app._retention_sections() == ()
