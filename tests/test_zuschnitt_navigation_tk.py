"""Zuschnitt dropdowns "Abgabe"/"Seite" in Schritt 1 and 2 (synthetic data, shared `korrektor_window`)."""

from __future__ import annotations

import pytest
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui.main_window_zuschnitt_navigation import cursor_after_resequence, cursor_for_student, cursor_for_student_step
from korrektor.core.domain.models import ExamProject, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso
from bw_gui.runtime import combobox_selection


def _pick(dropdown, key) -> None:
    """Pick ``key`` like a user would (the bw-gui pick handler runs synchronously)."""
    combobox_selection.set_index(dropdown.widget, dropdown.keys.index(key), notify=True)
    dropdown.widget.winfo_toplevel().focus_set()  # a real pick ends so (bw-gui `release_focus_after_list`, test_nav_dropdown_focus_tk)


def _open(window, folder, pages: dict[str, int]):
    """Exam with one PDF per name (``pages`` = page counts) and a Superseiten-Bereich on page 1."""
    folder.mkdir()
    for name, count in pages.items():
        build_pdf(folder / f"{name}.pdf", count, name)
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-zuschnitt-nav",
        exam_name="Mathe",
        folder_path=str(folder),
        created_at=now,
        updated_at=now,
        standard_page_count=1,
        students=[StudentExam(student_id=n.lower(), display_name=n, pdf_filename=f"{n}.pdf", pdf_page_count=c) for n, c in pages.items()],
        regions=[RegionAssignment("sup", "", 1, RegionBox(0, 0, 100, 100), ["1A"], ["A"])],
        tasks=[TaskDefinition("1A", "1A", 2.0)],
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window._extra_all_pages_var.set(False)
    window._superpage_var.set(False)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_reading_mode()
    settle(window)


@pytest.fixture
def zuschnitt(korrektor_window, tmp_path):
    """Opens an exam via ``zuschnitt(pages)``; leaves Zuschnitt and the Superseite switch clean afterwards."""
    window = korrektor_window
    yield lambda pages: (_open(window, tmp_path / "exam", pages), window)[1]
    window._superpage_var.set(False)
    window._extra_all_pages_var.set(False)
    window._return_to_overview()
    window.update()


def test_cursor_after_resequence_rules():
    walk = [(0, 2), (1, 1), (1, 3)]
    assert cursor_after_resequence(walk, (1, 1)) == 1  # still there
    assert cursor_after_resequence(walk, (1, 2)) == 2  # gone -> next after it
    assert cursor_after_resequence(walk, (1, 5)) == 0  # nothing after -> first
    assert cursor_after_resequence(walk, None) == 0


def test_cursor_for_student_keeps_page_else_highest_below_else_first():
    walk = [(0, 1), (0, 2), (1, 4), (1, 5)]
    assert cursor_for_student(walk, 0, 2) == 1  # same page
    assert cursor_for_student(walk, 0, 3) == 1  # no page 3 -> page 2
    assert cursor_for_student(walk, 1, 3) == 2  # nothing below -> first page (4)
    assert cursor_for_student(walk, 7, 1) is None  # not in the walk


def test_student_step_plain_falls_back_ctrl_skips_and_wraps():
    # Anna (0): 1, 2 · Anton (1): 1, 2, 3 · Ben (2): 1, 3
    walk = [(0, 1), (0, 2), (1, 1), (1, 2), (1, 3), (2, 1), (2, 3)]
    anton_3 = walk.index((1, 3))
    assert walk[cursor_for_student_step(walk, anton_3, -1, exact=False)] == (0, 2)  # Anna has no 3 -> her 2
    assert walk[cursor_for_student_step(walk, anton_3, -1, exact=True)] == (2, 3)  # Anna skipped, wraps to Ben
    assert walk[cursor_for_student_step(walk, anton_3, 1, exact=False)] == (2, 3)
    assert walk[cursor_for_student_step(walk, walk.index((2, 1)), 1, exact=False)] == (0, 1)  # wraps forward


def test_student_step_without_other_candidate_returns_none():
    walk = [(0, 1), (1, 1), (1, 3)]
    assert cursor_for_student_step(walk, 2, 1, exact=True) is None  # only Anton has page 3
    assert walk[cursor_for_student_step(walk, 2, 1, exact=False)] == (0, 1)
    assert cursor_for_student_step([(0, 1), (0, 2)], 1, 1, exact=False) is None  # one person only


def test_step2_keys_change_abgabe_and_up_down_walk_all_pages(zuschnitt):
    window = zuschnitt({"Anna": 2, "Anton": 3, "Ben": 3})  # page 1 = Superseite -> walk pages 2, 3
    window._toggle_zuschnitt_step()
    settle(window)
    assert window._extra_sequence == [(0, 2), (1, 2), (1, 3), (2, 2), (2, 3)]

    def at() -> tuple[int, int]:
        return window._extra_sequence[window._extra_cursor]

    _pick(window._extra_student_dropdown, "anton")  # keeps page 2
    assert at() == (1, 2)
    _pick(window._extra_page_dropdown, ("anton", 3))
    window._on_ctrl_arrow_key(-1)  # Anna has no page 3: skipped, wraps to Ben
    assert at() == (2, 3)
    window._on_left_key(None)
    assert at() == (1, 3)
    window._on_left_key(None)  # Anna has no page 3 -> her page 2
    assert at() == (0, 2)
    window._on_right_key(None)  # → Anton, page 2
    assert at() == (1, 2)
    window._on_down_key(None)  # ↓ = next page of the whole walk: Anton's page 3, not Ben
    assert at() == (1, 3)
    window._on_down_key(None)
    assert at() == (2, 2)
    window._on_up_key(None)
    assert at() == (1, 3)


def test_step2_real_key_events_reach_the_right_moves(zuschnitt):
    """Through the binder (event_generate), not the handlers: ↓ walks pages, → changes the Abgabe."""
    window = zuschnitt({"Anna": 3, "Ben": 3})  # walk: Anna 2, 3 · Ben 2, 3
    window._toggle_zuschnitt_step()
    settle(window)
    canvas = window._reading_canvas
    canvas.focus_force()  # same pattern as the other key tests (test_correction_segments_tk)
    settle(window)

    def press(key: str) -> tuple[int, int]:
        canvas.event_generate(f"<{key}>")
        settle(window)
        return window._extra_sequence[window._extra_cursor]

    assert press("Down") == (0, 3)
    assert press("Right") == (1, 3)
    assert press("Up") == (1, 2)
    assert press("Left") == (0, 2)


def test_step2_ctrl_arrow_without_other_abgabe_says_so(zuschnitt):
    window = zuschnitt({"Anna": 2, "Anton": 3})
    window._toggle_zuschnitt_step()
    settle(window)
    _pick(window._extra_student_dropdown, "anton")
    _pick(window._extra_page_dropdown, ("anton", 3))
    window._on_ctrl_arrow_key(1)
    assert window._extra_sequence[window._extra_cursor] == (1, 3)
    assert window._status_var.get() == "Keine andere Abgabe hat eine Seite 3 ohne Superseiten-Bereich"


def test_step1_person_and_page_dropdowns_move_the_view(zuschnitt):
    window = zuschnitt({"Anna": 3, "Ben": 1})
    assert window._reading_student_dropdown.keys == ("anna", "ben")
    assert window._reading_page_dropdown.keys == (1, 2, 3)

    _pick(window._reading_page_dropdown, 3)
    assert window._reading_page == 3
    assert "Seite 3/3" in window._reading_info_var.get()

    _pick(window._reading_student_dropdown, "ben")  # Ben has 1 page: page clamped
    assert window._reading_student_cursor == 1
    assert window._reading_page == 1
    assert window._reading_page_dropdown.keys == (1,)
    assert window._reading_page_dropdown.selected_key == 1


def test_step1_keys_change_abgabe_and_up_down_turn_pages(zuschnitt):
    window = zuschnitt({"Anna": 2, "Anton": 3, "Ben": 3})

    def at() -> tuple[int, int]:
        return window._reading_student_cursor, window._reading_page

    _pick(window._reading_student_dropdown, "anton")
    window._on_down_key(None)
    window._on_down_key(None)  # ↓ = next page of the same PDF
    assert at() == (1, 3)
    window._on_ctrl_arrow_key(-1)  # Anna has no page 3: skipped, wraps to Ben
    assert at() == (2, 3)
    window._on_left_key(None)
    window._on_left_key(None)  # Anna has no page 3 -> her page 2
    assert at() == (0, 2)
    _pick(window._reading_student_dropdown, "ben")  # pick keeps the page
    assert at() == (2, 2)
    window._on_up_key(None)
    assert at() == (2, 1)


def test_step1_ctrl_without_other_abgabe_and_superseite_say_so(zuschnitt):
    window = zuschnitt({"Anna": 2, "Anton": 3})
    _pick(window._reading_student_dropdown, "anton")
    _pick(window._reading_page_dropdown, 3)
    window._on_ctrl_arrow_key(1)
    assert (window._reading_student_cursor, window._reading_page) == (1, 3)
    assert window._status_var.get() == "Keine andere Abgabe hat eine Seite 3"

    window._superpage_var.set(True)
    window._on_superpage_toggle()
    window._on_right_key(None)  # Superseite: no person change, only a hint
    assert window._reading_student_cursor == 1
    assert window._status_var.get().startswith("Superseite: alle Abgaben übereinander")


def test_step1_superseite_locks_person_list_and_offers_all_pages(zuschnitt):
    window = zuschnitt({"Anna": 3, "Ben": 1})
    _pick(window._reading_student_dropdown, "ben")
    window._superpage_var.set(True)
    window._on_superpage_toggle()
    assert str(window._reading_student_dropdown.widget.cget("state")) == "disabled"
    assert window._reading_page_dropdown.keys == (1, 2, 3)

    _pick(window._reading_page_dropdown, 3)
    window._superpage_var.set(False)
    window._on_superpage_toggle()  # back to Ben (1 page): page 3 is clamped
    assert window._reading_page == 1
    assert window._reading_page_dropdown.selected_key == 1
    assert str(window._reading_student_dropdown.widget.cget("state")) == "readonly"


def test_step2_dropdowns_follow_walk_and_keep_position_when_walk_changes(zuschnitt):
    window = zuschnitt({"Anna": 2, "Ben": 2})
    window._toggle_zuschnitt_step()
    settle(window)
    assert window._extra_sequence == [(0, 2), (1, 2)]
    assert window._extra_student_dropdown.keys == ("anna", "ben")
    assert window._extra_page_dropdown.keys == (("anna", 2),)

    window._on_extra_all_pages_switch(True)
    _pick(window._extra_page_dropdown, ("anna", 1))
    assert window._current_extra_target()[1] == 1

    window._on_extra_all_pages_switch(False)  # (anna, 1) leaves the walk -> next entry (anna, 2)
    assert window._extra_sequence[window._extra_cursor] == (0, 2)
    assert window._extra_page_dropdown.selected_key == ("anna", 2)

    _pick(window._extra_student_dropdown, "ben")
    assert window._extra_sequence[window._extra_cursor] == (1, 2)
    assert window._extra_page_dropdown.keys == (("ben", 2),)


def test_single_entry_and_empty_walk(zuschnitt):
    window = zuschnitt({"Anna": 2})
    window._toggle_zuschnitt_step()
    settle(window)
    assert window._extra_student_dropdown.keys == ("anna",)
    assert str(window._extra_student_dropdown.widget.cget("state")) == "readonly"

    window._extra_sequence = []
    window._sync_extra_nav_dropdowns()
    assert window._extra_student_dropdown.selected_key is None
    assert str(window._extra_page_dropdown.widget.cget("state")) == "disabled"
