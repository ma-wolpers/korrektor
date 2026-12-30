"""Fenster „Erwartungshorizont bearbeiten“ (echtes Tk, synthetische Klausur, Blattwerk-Attrappe)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from bw_gui.testing.keys import press_key
from bw_gui.testing.theme_audit import audit_theme, format_findings
from bw_gui.theming import THEME_ORDER
from bw_gui.theming._theme_manager import get_theme  # the audit needs the theme's values; tests only
from test_correction_segments_tk import _exam
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.expectation_editor import ExpectationEditor
from korrektor.adapters.gui.ui_intent_controller_expectation_edit import ExpectationSaveResult
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.grading_catalog import catalog_from_dict
from korrektor.core.domain.catalog_edit import EditRefused, EditView, KindChoice, RawExpectation
from tests.catalog_fixtures import catalog_data
from tests.fake_catalog_source import FakeCatalogSource, kbw_bytes, with_source

CTRL = 0x4


class _Session:
    """Das Hauptfenster in der Korrektur von 1A und die Fragen, die gestellt wurden."""

    def __init__(self, window, kbw, fake) -> None:
        self.window, self.kbw, self.fake = window, kbw, fake
        self.questions: list[str] = []
        self.answer = True

    @property
    def editor(self):
        return self.window._expectation_editor

    def open(self):
        self.window._edit_expectations_button.invoke()
        settle(self.window, 120)
        return self.editor

    def shown(self) -> list[str]:
        return self.window._expectation_view.text.get("1.0", "end-1c").splitlines()


@pytest.fixture
def session(korrektor_window, tmp_path, monkeypatch):
    """1A bis 2A; 1A, 1B stehen in der `.kbw`; Anna hat in 1A beide Erwartungen abgehakt."""
    window = korrektor_window
    shared_deps = window._controller._deps
    fake = with_source(window._controller, FakeCatalogSource())
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "Anna.pdf", 2, "Anna")
    build_pdf(folder / "Ben.pdf", 1, "Ben")
    raw = catalog_data()
    raw["tasks"][2]["expectations"] = []
    raw["tasks"][2].update(code="2A", subtask="a")
    kbw = tmp_path / "probe.kbw"
    kbw.write_bytes(kbw_bytes(raw))
    exam = _exam(folder)
    exam.catalog_link = CatalogLink(str(kbw), "t", raw)
    exam.expectation_ticks = {"anna": {"1A": [0, 1]}}
    window._controller._write_scores_csv(exam=exam, entries=[("anna", "1A", 2.0, 2.0)])
    exam_file = window.deps.exam_repository.save_exam(exam)
    result = _Session(window, kbw, fake)
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda title, text, **k: result.questions.append(text) or result.answer)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_correction_mode()
    settle(window, 150)
    yield result
    result.answer = True
    editor = getattr(window, "_expectation_editor", None)
    if editor is not None and editor.popup.winfo_exists():
        editor.popup._request_close()
    window._expectation_editor = None
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window._controller._deps = shared_deps
    window.update()


def _locked(editor) -> bool:
    return editor.save_button.instate(["disabled"])


def test_the_window_shows_every_value_and_the_sum(session):
    session.window._cycle_correction_task(1)
    settle(session.window)
    editor = session.open()
    lines = editor.table.lines
    assert [line.text.get() for line in lines][:2] == ["Klares Urteil", "Weg eins begründet"]
    assert [line.points_var.get() for line in lines] == ["1", "2", "1", "1", "0,5"]
    assert [line.count_var.get() for line in lines] == ["immer", "Weg a", "Weg b", "Weg b", "Abzug"]
    assert editor.sum_var.get() == "Summe 3 von 3 P" and editor.problem_var.get() == "" and not _locked(editor)
    assert "Weg c" in lines[0].count.cget("values") and editor.notes is not None


def test_a_wrong_sum_locks_saving_until_it_fits(session):
    editor = session.open()
    editor.table.lines[0].points_var.set("0,5")
    assert editor.sum_var.get() == "Summe 1,5 von 2 P" and "ergeben 1,5 P" in editor.problem_var.get() and _locked(editor)
    editor.save()  # Strg+Enter läuft an der Sperre nicht vorbei
    assert session.fake.requests == [] and editor.popup.winfo_exists()
    editor.add_button.invoke()
    assert editor.problem_var.get().startswith("Zeile 3: Hier fehlt der Text")
    new = editor.table.lines[-1]
    new.text.text.insert("1.0", "Dritte Erwartung")
    new.points_var.set("0,5")
    settle(session.window)
    assert editor.sum_var.get() == "Summe 2 von 2 P" and not _locked(editor)


def test_ctrl_enter_in_the_text_saves_and_undo_brings_the_file_back(session):
    before = session.kbw.read_bytes()
    editor = session.open()
    field = editor.table.lines[0].text
    field.set("Schleife *erkannt*")
    settle(session.window)
    assert press_key(field.text, "Return", state=CTRL)
    settle(session.window, 120)
    assert not editor.popup.winfo_exists() and session.questions == []
    assert session.shown()[0] == "1  Schleife *erkannt*  (1 P)" and session.kbw.read_bytes() != before
    assert session.window._current_exam.expectation_ticks == {"anna": {"1A": [0, 1]}}
    session.window._controller.undo()
    settle(session.window, 120)
    assert session.kbw.read_bytes() == before and session.shown()[0].startswith("1  Schleife: wiederhole")


def test_deleting_a_ticked_expectation_asks_and_updates_the_points_field(session):
    editor = session.open()
    editor.table.lines[0].remove.invoke()
    editor.table.lines[0].points_var.set("1")
    editor.add_button.invoke()
    editor.table.lines[-1].text.set("Neu")
    editor.table.lines[-1].points_var.set("1")
    settle(session.window)
    session.answer = False
    editor.save()
    assert "Anna, 1A: 2 → 1 P" in session.questions[-1] and editor.popup.winfo_exists()
    session.answer = True
    editor.save()
    settle(session.window, 120)
    assert not editor.popup.winfo_exists() and session.shown() == ["1  Bedingung genannt  (1 P)", "2  Neu  (1 P)"]
    scores = session.window.deps.score_repository.load_scores(exam=session.window._current_exam)
    assert scores == {"anna": {"1A": 1.0}}


def test_a_refusal_names_the_line_and_keeps_the_input(session):
    editor = session.open()
    session.fake.refusal = EditRefused("geht nicht", ("1A", False), 1)
    editor.table.lines[1].text.set("1. Nummer")
    editor.save()
    assert editor.problem_var.get() == "Zeile 2: geht nicht" and editor.table.lines[1].text.get() == "1. Nummer" and not _locked(editor)


def test_escape_closes_at_once_without_changes_and_asks_with_changes(session):
    editor = session.open()
    editor.popup._on_escape_close()
    assert not editor.popup.winfo_exists() and session.questions == []
    editor = session.open()
    editor.table.lines[0].points_var.set("x")
    session.answer = False
    editor.popup._on_escape_close()
    assert editor.popup.winfo_exists() and session.questions == ["Änderungen verwerfen?"]


def test_options_show_one_shared_maximum(session):
    editor = session.open()
    assert not editor._cap_fields.winfo_manager()
    for line in editor.table.lines:
        line.count_var.set("Auswahl")
    editor.refresh()
    assert editor._cap_fields.winfo_manager() == "pack" and "Höchstwert" in editor.problem_var.get()
    editor.cap_var.set("2")
    assert editor.problem_var.get() == "" and editor.sum_var.get() == "Summe 2 von 2 P"
    [edit] = editor.edits()
    assert [str(item.raw.cap) for item in edit.items] == ["2", "2"]


def test_a_task_without_expectations_can_get_its_first_one(session):
    session.window._cycle_correction_main_task(1)
    settle(session.window)
    assert session.window._selected_correction_task()[0] == "2A" and session.shown() == ["Noch keine Erwartungen."]
    editor = session.open()
    assert editor.table.lines == () and editor.sum_var.get() == "Summe –"
    editor.add_button.invoke()
    editor.table.lines[0].text.set("Die erste")
    editor.table.lines[0].points_var.set("2")
    editor.save()
    settle(session.window, 120)
    assert session.shown() == ["1  Die erste  (2 P)"]


def test_notes_of_the_whole_task_are_text_only(session):
    editor = session.open()
    editor.notes.add()
    [line] = editor.notes.lines
    assert line.points is None and editor.problem_var.get().startswith("Hinweis 1:")
    line.text.set("Hinweis für alle")
    settle(session.window)
    [edit] = editor.edits()
    assert (edit.code, edit.notes, edit.items[0].raw.text, edit.items[0].raw.points) == ("1", True, "Hinweis für alle", None)


def test_a_long_text_is_shown_as_a_whole_and_tab_leaves_the_field(session):
    editor = session.open()
    field = editor.table.lines[0].text
    field.set("Ein sehr langer Erwartungstext, der sicher umbricht. " * 6)
    settle(session.window, 120)
    assert int(field.text.cget("height")) > 1 and field.text.yview() == (0.0, 1.0)
    before = field.get_raw()
    assert press_key(field.text, "Tab") and field.get_raw() == before


def _bare_editor(window) -> ExpectationEditor:
    """Das Fenster ohne geöffnete Klausur: 1B der synthetischen Klausur, Speichern ohne Wirkung."""
    entries = [
        RawExpectation(e["plain"], Decimal(e["points"]), path=e["path"], kind=e["kind"])
        for e in catalog_data()["tasks"][1]["expectations"]
    ]
    view = EditView("d", catalog_data(), (KindChoice("formales", "Formales", "", False),), {("1B", False): tuple(entries), ("1", True): (RawExpectation("Hinweis"),)}, False)
    return ExpectationEditor(
        window.root, theme_key=window._tooltip_theme_key, task=catalog_from_dict(catalog_data()).task("1B"), view=view,
        save=lambda _edits: ExpectationSaveResult(), on_saved=lambda: None,
        key_context={"hsm_contract": window._hsm_contract, "on_dispatch": window._record_laufkern_intent_dispatch},
    )


def test_every_theme_colours_the_whole_window(korrektor_window):
    window = korrektor_window
    original = window._tooltip_theme_key
    try:
        for theme_key in THEME_ORDER:
            window.apply_theme(theme_key)
            editor = _bare_editor(window)
            editor.table.lines[0].count_var.set("Auswahl")  # the shared maximum is on screen too
            editor.refresh()
            window.update_idletasks()
            findings = audit_theme(editor.popup._popup_window, get_theme(theme_key).values())
            editor._closing_after_save = True
            editor.popup._request_close()
            assert not findings, f"{theme_key}\n{format_findings(findings)}"
    finally:
        window.apply_theme(original)


def test_everything_fits_at_the_smallest_size(korrektor_window):
    window = korrektor_window
    editor = _bare_editor(window)
    try:
        editor.popup.geometry("720x420")
        settle(window, 120)
        right_edge = editor.popup.winfo_rootx() + editor.popup.winfo_width()
        for line in editor.table.lines:
            assert line.text.winfo_width() > 250
            assert line.remove.winfo_rootx() + line.remove.winfo_width() <= right_edge
        bottom = editor.popup.winfo_rooty() + editor.popup.winfo_height()
        assert editor.save_button.winfo_viewable() and editor.save_button.winfo_rooty() + editor.save_button.winfo_height() <= bottom
    finally:
        editor.popup._request_close()


def test_title_button_and_switch_fit_side_by_side(session):
    window = session.window
    button, switch = window._edit_expectations_button, window._scoring_mode_switch
    row = button.master
    title = row.winfo_children()[0]
    for widget in (title, button, switch):
        assert widget.winfo_width() >= widget.winfo_reqwidth()
    assert title.winfo_x() + title.winfo_width() <= button.winfo_x() and button.winfo_x() + button.winfo_width() <= switch.winfo_x()
