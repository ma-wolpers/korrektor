"""Real-Tk check of the expectation horizon below the points field (synthetic exam and catalog, shared `korrektor_window`)."""

from __future__ import annotations

import pytest
from blattwerk_fixtures import manifest
from test_correction_segments_tk import _exam
from tk_test_support import build_pdf, settle

from app.adapters.gui import dialog_services
from app.adapters.gui.main_window_correction_checklist import CHECKLIST_KEYS_HINT
from app.core.domain.blattwerk_catalog import BlattwerkLink
from bw_gui.testing.keys import press_key
from bw_gui.widgets import Checkbox, Switch


def _open_linked(window, tmp_path, catalog: dict) -> None:
    """Exam with tasks 1A, 1B, 2A linked to ``catalog``, opened in the correction view."""
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "Anna.pdf", 2, "Anna")
    build_pdf(folder / "Ben.pdf", 1, "Ben")
    exam = _exam(folder)
    exam.blattwerk = BlattwerkLink("probe.kbw", "t", catalog)
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_correction_mode()
    settle(window, 150)


def _close(window) -> None:
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window.update()


@pytest.fixture
def linked_correction(korrektor_window, tmp_path, monkeypatch):
    """Tasks 1A, 1B, 2A; the catalog knows 1A and 1B (2A is not in the `.kbw`)."""
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    _open_linked(korrektor_window, tmp_path, manifest())
    yield korrektor_window
    _close(korrektor_window)


def test_a_long_abhakeliste_is_shown_whole_without_its_own_scrolling(korrektor_window, tmp_path, monkeypatch):
    """Regression: the view counted text lines, so taller switches were cut off and it scrolled."""
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    catalog = manifest()
    first = catalog["tasks"][0]
    template = first["expectations"][1]
    first["expectations"] = [
        {**template, "index": i, "plain": f"Erwartung {i}: " + "ein recht langer Text, der umbricht " * 3, "points": "0.25",
         "runs": [{"kind": "text", "text": f"Erwartung {i}: " + "ein recht langer Text, der umbricht " * 3, "bold": False, "italic": False}]}
        for i in range(8)
    ]
    window = korrektor_window
    _open_linked(window, tmp_path, catalog)
    try:
        window._scoring_mode_switch.invoke()
        settle(window, 150)
        assert sorted(window._expectation_boxes) == list(range(1, 9))
        assert window._expectation_view.text.yview() == (0.0, 1.0)
        assert all(box.winfo_ismapped() for box in window._expectation_boxes.values())
    finally:
        _close(window)


def _shown(window) -> list[str]:
    return window._expectation_view.text.get("1.0", "end-1c").splitlines()


def test_horizon_follows_the_task_and_hides_for_codes_outside_the_kbw(linked_correction):
    window = linked_correction
    frame = window._expectation_frame
    assert window._selected_correction_task()[0] == "1A"
    assert frame.winfo_manager() == "grid" and int(frame.grid_info()["row"]) == 1
    assert window._expectation_title_var.get() == "Erwartungshorizont 1A (aus Blattwerk)"
    assert _shown(window) == ["1  Schleife: wiederhole fortlaufend  (1 P)", "2  Bedingung genannt  (1 P)"]
    text = window._expectation_view.text
    assert "italic" in text.tag_names("1.13")  # *wiederhole fortlaufend* stays italic
    assert text.yview() == (0.0, 1.0)  # both lines visible, the view never scrolls itself

    window._cycle_correction_task(1)
    settle(window)
    assert _shown(window) == [
        "1  Klares Urteil  (1 P)",
        "Weg a",
        "2  Weg eins begründet  (2 P)",
        "Weg b",
        "3  Weg zwei, Teil 1  (1 P)",
        "4  Weg zwei, Teil 2  (1 P)",
        "Abzüge",
        "5  Falsche Schreibweise  (−0,5 P)",
    ]

    window._cycle_correction_main_task(1)
    settle(window)
    assert window._selected_correction_task()[0] == "2A"
    assert frame.winfo_manager() == ""


def test_abhakeliste_digit_keys_tick_and_points_follow(linked_correction):
    """1A (2 P) matches the kbw: switches 1 and 2, digit 2 ticks, points read-only; 1B (1 P here, 3 P in the kbw) stays on the points field."""
    window = linked_correction
    assert window._expectation_hint_var.get().startswith("Tasten 1–9, 0: Punkte")
    window._scoring_mode_switch.invoke()
    settle(window)
    assert window._current_exam.scoring_mode == "checklist"
    assert sorted(window._expectation_boxes) == [1, 2]
    # a tick on the content is a Checkbox, the scoring mode a Switch (bw-gui toggle contract R8)
    assert all(isinstance(box, Checkbox) for box in window._expectation_boxes.values())
    assert isinstance(window._scoring_mode_switch, Switch)
    assert str(window._correction_points_entry.cget("state")) == "disabled"
    assert window._expectation_hint_var.get() == CHECKLIST_KEYS_HINT

    assert press_key(window._correction_canvas, "2", char="2")
    settle(window)
    assert window._current_exam.expectation_ticks == {"anna": {"1A": [1]}}
    assert window._correction_points_var.get() == "1.00"
    assert window._expectation_boxes[2].cget("text") == "2"

    window._cycle_correction_task(1)
    settle(window)
    assert window._selected_correction_task()[0] == "1B"
    assert not window._expectation_boxes
    assert str(window._correction_points_entry.cget("state")) == "normal"
    assert window._expectation_hint_var.get().startswith("Abhakeliste hier nicht möglich: 1B hat in dieser Klausur 1 P, in Blattwerk 3 P.")

    window._cycle_correction_task(-1)
    settle(window)
    assert window._controller.undo()  # the tick and its points go back together
    settle(window)
    assert window._current_exam.expectation_ticks == {}
    assert window._correction_points_var.get() == ""
    assert window._scoring_mode_var.get() is True
