"""Real-Tk test: no way out of the Scan-Werkstatt loses pending edits without a question (synthetic data only)."""

from __future__ import annotations

import pytest
from test_scan_workshop_tk import scan_window  # noqa: F401
from tk_test_support import pdf_texts, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.main_window_types import DraftRegion
from korrektor.core.domain.models import TaskDefinition

WAYS = {
    "zurueck": lambda window: window._leave_scan_workshop(),
    "zuschnitt": lambda window: window._start_reading_mode(),
    "korrektur": lambda window: window._start_correction_mode(),
    "uebersicht": lambda window: window._return_to_overview(),
    "schliessen": lambda window: window._on_close_requested(),
}


@pytest.fixture
def pending(scan_window, monkeypatch):  # noqa: F811
    """``(window, folder, questions, answer)`` with one pending edit; the leave question gets ``answer["choice"]``."""
    window, folder = scan_window
    questions: list[str] = []
    answer: dict[str, str | None] = {"choice": None}
    monkeypatch.setattr(dialog_services.choicedialog, "askchoice", lambda _t, text, _o, **_k: questions.append(text) or answer["choice"])
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda *a, **_k: pytest.fail(f"zweite Frage: {a}"))
    monkeypatch.setattr(window, "_on_main_window_close", lambda: True)
    window._scan_move_page(1)
    yield window, folder, questions, answer
    answer["choice"] = "discard"
    window._draft_regions.clear()
    if window._correction_mode_active:
        window._stop_correction_mode(silent=True)


@pytest.mark.parametrize("way", WAYS)
def test_every_way_out_asks_once_and_cancelling_stays(pending, way):
    window, folder, questions, _answer = pending
    window._current_exam.tasks.append(TaskDefinition(code="1A", name="1A", max_points=2.0))  # so that the correction could start
    session = window._scan_session
    WAYS[way](window)
    settle(window)
    assert len(questions) == 1 and "1 Person(en)" in questions[0]
    assert window._active_view == "scan_workshop" and window._scan_session is session and session.changed_pdfs() == ["a.pdf"]
    assert not window._reading_active and not window._correction_mode_active
    assert pdf_texts(folder / "a.pdf") == ["A 1", "A 2", "A 3"]


@pytest.mark.parametrize(("choice", "texts"), [("discard", ["A 1", "A 2", "A 3"]), ("apply", ["A 2", "A 1", "A 3"])])
def test_the_zuschnitt_starts_after_the_answer(pending, choice, texts):
    window, folder, questions, answer = pending
    answer["choice"] = choice
    window._start_reading_mode()
    settle(window)
    assert len(questions) == 1 and window._active_view == "reading" and window._scan_session is None
    assert pdf_texts(folder / "a.pdf") == texts
    window._leave_reading_view()


def test_open_drafts_are_named_in_the_same_question(pending):
    window, _folder, questions, _answer = pending
    window._draft_regions["d1"] = DraftRegion("d1", "", 1, (10.0, 10.0, 90.0, 90.0), ["Q"])
    assert window._return_to_overview() is False
    assert len(questions) == 1 and "gehen verloren:\n" in questions[0] and "Bereich Q" in questions[0]


def test_starting_the_open_werkstatt_again_keeps_the_edits(pending):
    window, _folder, questions, _answer = pending
    session = window._scan_session
    window._start_scan_workshop()
    assert window._scan_session is session and session.changed_pdfs() == ["a.pdf"] and questions == []


def test_another_exam_cannot_replace_pending_edits(pending, monkeypatch):
    window, _folder, _questions, _answer = pending
    infos: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda _t, text, **_k: infos.append(text))
    monkeypatch.setattr(window._controller, "create_exam", lambda: pytest.fail("Neue Klausur gestartet"))
    monkeypatch.setattr(window._controller, "open_selected_exam", lambda: pytest.fail("andere Klausur geöffnet"))
    window._menu_create_exam()
    window._menu_open_selected_exam()
    window._menu_edit_exam_details()
    assert len(infos) == 3 and all("übernehmen oder verwerfen" in text for text in infos)
    assert window._scan_session.changed_pdfs() == ["a.pdf"]
