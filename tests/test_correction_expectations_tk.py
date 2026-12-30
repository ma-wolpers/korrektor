"""Real-Tk check of the expectation horizon below the points field (synthetic exam and catalog, shared `korrektor_window`)."""

from __future__ import annotations

import pytest
from catalog_fixtures import catalog_data
from test_correction_segments_tk import _exam
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui.main_window_correction_checklist import CHECKLIST_KEYS_HINT
from korrektor.core.domain.catalog_link import CatalogLink
from bw_gui.testing.keys import press_key
from bw_gui.widgets import Checkbox, CountBox, Switch


def _open_linked(window, tmp_path, catalog: dict) -> None:
    """Exam with tasks 1A, 1B, 2A linked to ``catalog``, opened in the correction view."""
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "Anna.pdf", 2, "Anna")
    build_pdf(folder / "Ben.pdf", 1, "Ben")
    exam = _exam(folder)
    exam.catalog_link = CatalogLink("probe.kbw", "t", catalog)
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
    _open_linked(korrektor_window, tmp_path, catalog_data())
    yield korrektor_window
    _close(korrektor_window)


def test_a_long_abhakeliste_is_shown_whole_without_its_own_scrolling(korrektor_window, tmp_path, monkeypatch):
    """Regression: the view counted text lines, so taller switches were cut off and it scrolled."""
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    catalog = catalog_data()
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
        assert all(item.box.winfo_ismapped() for item in window._expectation_boxes.values())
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


def test_formulas_are_pictures_and_unsupported_ones_stay_readable(korrektor_window, tmp_path, monkeypatch):
    """``kind="math"`` of the manifest: ``$`` and ``$$`` set in the line, in both modes; a matrix keeps its source."""
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    catalog = catalog_data()
    matrix = r"$$\begin{pmatrix}1\\2\end{pmatrix}$$"
    first, second = catalog["tasks"][0]["expectations"]
    for expectation, sources in ((first, ("$x^2$", r"$$\frac{6}{10}$$")), (second, (matrix,))):
        expectation["runs"] = [{"kind": "text", "text": "Term ", "bold": False, "italic": False}]
        expectation["runs"] += [{"kind": "math", "text": source, "bold": False, "italic": False} for source in sources]
    window = korrektor_window
    _open_linked(window, tmp_path, catalog)
    try:
        text = window._expectation_view.text
        assert len(text.image_names()) == 2
        assert _shown(window) == ["1  Term   (1 P)", f"2  Term {matrix}  (1 P)"]
        window._scoring_mode_switch.invoke()
        settle(window, 150)
        assert len(text.image_names()) == 2
        assert sorted(window._expectation_boxes) == [1, 2]
        assert text.yview() == (0.0, 1.0)
    finally:
        _close(window)


def test_abhakeliste_digit_keys_tick_and_points_follow(linked_correction):
    """1A (2 P) matches the kbw: switches 1 and 2, digit 2 ticks, points read-only; 1B (1 P here, 3 P in the kbw) stays on the points field."""
    window = linked_correction
    assert window._expectation_hint_var.get().startswith("Tasten 1–9, 0: Punkte")
    window._scoring_mode_switch.invoke()
    settle(window)
    assert window._current_exam.scoring_mode == "checklist"
    assert sorted(window._expectation_boxes) == [1, 2]
    # a tick on the content is a Checkbox, the scoring mode a Switch (bw-gui toggle contract R8)
    assert all(isinstance(item.box, Checkbox) for item in window._expectation_boxes.values())
    assert isinstance(window._scoring_mode_switch, Switch)
    assert str(window._correction_points_entry.cget("state")) == "disabled"
    assert window._expectation_hint_var.get() == CHECKLIST_KEYS_HINT

    assert press_key(window._correction_canvas, "2", char="2")
    settle(window)
    assert window._current_exam.expectation_ticks == {"anna": {"1A": [1]}}
    assert window._correction_points_var.get() == "1"
    assert window._expectation_boxes[2].box.cget("text") == "2"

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


def _supercheck(window, number: int) -> bool:
    """What the box shows: ticked and the Supercheck flag (ttk ``selected`` + ``user1``)."""
    return window._expectation_boxes[number].box.instate(["selected", "user1"])


def test_ctrl_digit_ticks_for_everybody_like_alle_fertig_and_shows_the_supercheck(linked_correction):
    """Anna and Ben, 1A: Ctrl+2 ticks both (Supercheck), again removes both; one undo step each."""
    window = linked_correction
    window._scoring_mode_switch.invoke()
    settle(window)
    assert press_key(window._correction_canvas, "2", state=0x4)
    settle(window)
    assert window._current_exam.expectation_ticks == {"anna": {"1A": [1]}, "ben": {"1A": [1]}}
    assert window._correction_points_var.get() == "1"
    assert _supercheck(window, 2) and not _supercheck(window, 1)
    assert window._status_var.get() == "Erwartung 2 bei 2 Abgaben abgehakt."

    window._change_correction_student(1)  # Ben sees the same
    settle(window)
    assert _supercheck(window, 2)
    assert press_key(window._correction_canvas, "2", char="2")  # Ben alone: no longer everybody
    settle(window)
    window._change_correction_student(-1)
    settle(window)
    assert window._expectation_boxes[2].box.instate(["selected"]) and not _supercheck(window, 2)

    window._on_expectation_ticked_all(2)  # Anna still has it: like "Alle fertig", everybody loses it
    settle(window)
    assert window._current_exam.expectation_ticks == {"anna": {"1A": []}, "ben": {"1A": []}}
    assert window._status_var.get() == "Erwartung 2 bei 1 Abgabe entfernt."
    assert window._controller.undo()
    settle(window)
    assert window._current_exam.expectation_ticks == {"anna": {"1A": [1]}, "ben": {"1A": []}}

    box = window._expectation_boxes[1].box  # a real Ctrl+click reaches the same group action
    box.event_generate("<Enter>", x=2, y=2)
    box.event_generate("<ButtonPress-1>", x=2, y=2, state=0x4)
    box.event_generate("<ButtonRelease-1>", x=2, y=2, state=0x104)
    settle(window)
    assert window._status_var.get() == "Erwartung 1 bei 2 Abgaben abgehakt."


def test_finished_people_are_greyed_out_and_left_out_of_the_group_action(linked_correction, monkeypatch):
    window = linked_correction
    window._scoring_mode_switch.invoke()
    settle(window)
    window._change_correction_student(1)
    settle(window)
    monkeypatch.setattr(window, "_all_tasks_scored_for_current_area", lambda: True)
    window._on_correction_finished_toggled(True)  # Ben finished
    settle(window)
    assert all(item.box.instate(["disabled"]) for item in window._expectation_boxes.values())
    assert press_key(window._correction_canvas, "1", char="1")
    assert window._status_var.get().startswith("Fertig korrigiert – Häkchen sind gesperrt")

    window._change_correction_student(-1)  # Anna: changeable, the group is only Anna
    settle(window)
    assert all(item.box.instate(["!disabled"]) for item in window._expectation_boxes.values())
    window._on_expectation_ticked_all(1)
    settle(window)
    assert window._current_exam.expectation_ticks == {"anna": {"1A": [0]}}
    assert window._status_var.get() == "Erwartung 1 bei 1 Abgabe abgehakt – 1 Abgabe fertig korrigiert, unverändert."
    assert _supercheck(window, 1)


def _with_deductions(catalog: dict) -> dict:
    """1A (2 P) gets "je Fehler" (−0,5 P, counts up to 4) and a Lernhilfe (−1 P, one-off) as numbers 3 and 4."""
    first = catalog["tasks"][0]
    template = first["expectations"][1]
    for index, plain, points, kind in ((2, "Je Fehler", "-0.5", None), (3, "Lernhilfe genutzt", "-1", "lernhilfe")):
        first["expectations"].append({
            **template, "index": index, "plain": plain, "points": points, "deduction": True, "kind": kind,
            "runs": [{"kind": "text", "text": plain, "bold": False, "italic": False}],
        })
    return catalog


def _count_click(window, number: int, state: int = 0) -> None:
    """A real click on the count box of expectation ``number`` (``state`` = modifier bits)."""
    part = window._expectation_boxes[number].box._number
    part.event_generate("<Enter>", x=2, y=2)
    part.event_generate("<ButtonPress-1>", x=2, y=2, state=state)
    part.event_generate("<ButtonRelease-1>", x=2, y=2, state=state | 0x100)
    settle(window)


def test_a_deduction_per_mistake_counts_up_to_the_whole_task_and_wraps(korrektor_window, tmp_path, monkeypatch):
    """Digit 3 counts the deduction (+1 each, Ctrl too), wraps after 4; Shift+click counts back; the Lernhilfe stays a tick."""
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    window = korrektor_window
    _open_linked(window, tmp_path, _with_deductions(catalog_data()))
    try:
        window._scoring_mode_switch.invoke()
        settle(window)
        counter, lernhilfe = window._expectation_boxes[3], window._expectation_boxes[4]
        assert isinstance(counter.box, CountBox) and counter.counted and counter.box.maximum == 4
        assert isinstance(lernhilfe.box, Checkbox) and not lernhilfe.counted
        for key in "1233":
            assert press_key(window._correction_canvas, key, char=key)
            settle(window)
        assert window._current_exam.expectation_ticks == {"anna": {"1A": [0, 1, 2, 2]}}
        assert window._correction_points_var.get() == "1" and counter.variable.get() == 2
        assert press_key(window._correction_canvas, "3", state=0x4)  # Ctrl: no group action, just +1
        settle(window)
        assert window._current_exam.expectation_ticks == {"anna": {"1A": [0, 1, 2, 2, 2]}}
        assert "ben" not in window._current_exam.expectation_ticks
        _count_click(window, 3)                                       # 4 = the whole task
        assert window._correction_points_var.get() == "0"
        _count_click(window, 3)                                       # wraps to 0
        assert window._current_exam.expectation_ticks == {"anna": {"1A": [0, 1]}}
        _count_click(window, 3, state=0x1)                            # Shift: back from 0 to 4
        assert counter.variable.get() == 4 and str(counter.box._number.cget("text")) == "4"
        assert window._controller.undo()                              # one undo step per count
        settle(window)
        redrawn = window._expectation_boxes[3]                        # undo redraws the horizon
        assert window._current_exam.expectation_ticks == {"anna": {"1A": [0, 1]}} and redrawn.variable.get() == 0
    finally:
        _close(window)


def test_plus_and_minus_leave_the_points_to_the_abhakeliste(linked_correction):
    """Stufe 2.11: while the ticks score 1A, + and - save nothing and say why; 1B (no checklist) takes them."""
    window = linked_correction
    assert "+ volle Punkte" in window._expectation_hint_var.get()
    window._scoring_mode_switch.invoke()
    settle(window)
    assert press_key(window._correction_canvas, "plus", char="+")
    settle(window)
    assert window._correction_points_var.get() == "" and "Häkchen" in window._status_var.get()

    window._cycle_correction_task(1)
    settle(window)
    assert press_key(window._correction_canvas, "plus", char="+")
    settle(window)
    assert window._correction_points_var.get() == "1"  # 1B has 1 P in this exam
