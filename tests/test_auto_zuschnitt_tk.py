""""Aufgaben erkennen" in Zuschnitt Schritt 2 on a real window: invented pages instead of read ones, synthetic exam.

Anna and Ben have three pages each and no region yet. Anna wrote "2a)", "b)" on
page 1 and "c)" on page 2; Ben's letters come without any task number.
"""

from __future__ import annotations

import time

import fitz
import numpy as np
import pytest
from PIL import Image

from korrektor.adapters.gui import main_window_auto_zuschnitt as auto
from korrektor.adapters.gui.main_window_region_specs import frame_caption
from korrektor.core.domain.mark_samples import MarkSample
from korrektor.core.domain.mark_sequence import MarkEvidence
from korrektor.core.domain.mark_suggestions import ReadPage
from korrektor.core.domain.models import PlannedTask
from korrektor.infrastructure.imaging import mark_reading_run
from korrektor.infrastructure.imaging.analysis_progress import Progress
from korrektor.infrastructure.imaging.mark_classifier import load_classifier
from korrektor.infrastructure.imaging.mark_reader import ReadPlaces
from test_mark_reader import _page as _page_image
from tk_test_support import build_pdf, settle

PLAN = "1A-C:2; 2A-D:3"
MARKS = {
    ("Anna.pdf", 1): {100: (2, "A"), 300: (0, "B")},
    ("Anna.pdf", 2): {100: (0, "C")},
    ("Ben.pdf", 1): {100: (0, "B"), 300: (0, "C")},
    ("Ben.pdf", 2): {100: (0, "C")},
}


def _page(place, odds: float = 6.0) -> ReadPage:
    """What reading ``place`` yields: a written line per mark, nothing on pages without any."""
    lines = MARKS.get(place, {})
    writing = [(x, y - 5.0, x + 8.0, y + 5.0) for y in lines for x in range(50, 300, 10)]
    evidence = [MarkEvidence(place[1], 50.0, float(y), 10.0, {form: odds}) for y, form in lines.items()]
    return ReadPage(place[1], 595.0, 842.0, writing, 10.0, evidence)


@pytest.fixture
def window(korrektor_window, tmp_path, monkeypatch):
    """Schritt 2 of an exam on own paper; reading is replaced by `MARKS`, the prompt answers with `PLAN`."""
    from korrektor.core.domain.models import ExamProject, StudentExam, utc_now_iso

    folder = tmp_path / "exam"
    folder.mkdir()
    for name in ("Anna", "Ben"):
        build_pdf(folder / f"{name}.pdf", 3, name)
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-auto",
        exam_name="Mathe",
        folder_path=str(folder),
        created_at=now,
        updated_at=now,
        standard_page_count=3,
        students=[StudentExam(student_id=n.lower(), display_name=n, pdf_filename=f"{n}.pdf", pdf_page_count=3) for n in ("Anna", "Ben")],
        regions=[],
        tasks=[],
    )
    window = korrektor_window

    def read(places, _draw, _classifier):
        for done, _place in enumerate(places):
            yield Progress(done, len(places), "Aufgaben erkennen")
        return {place: ReadPlaces(_page(place), []) for place in places}

    monkeypatch.setattr(auto, "read_places", read)
    monkeypatch.setattr(auto.simpledialog, "askstring", lambda *_a, **_k: PLAN)
    for module in ("ui_intent_controller_regions", "main_window_region_specs", "zuschnitt_drafts"):
        monkeypatch.setattr(f"korrektor.adapters.gui.{module}.messagebox.showerror", lambda title, text, **_: pytest.fail(f"{title}: {text}"))
    exam_file = window.deps.exam_repository.save_exam(exam)
    window._extra_all_pages_var.set(False)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._start_extra_mode()
    settle(window)
    yield window
    window._discard_drafts()
    window._return_to_overview()
    window.update()


def _recognise(window) -> None:
    window._auto_button.invoke()
    settle(window, 150)
    assert window._auto_run is None


def _texts(window, pdf: str) -> list[tuple[int, str]]:
    """Open frames of one person: page and text, from top to bottom."""
    drafts = sorted((d for d in window._draft_regions.values() if d.student_pdf == pdf), key=lambda d: (d.page_number, d.box[1]))
    return [(d.page_number, d.typed_text) for d in drafts]


def _saved(window) -> list[tuple[str, int, tuple[str, ...]]]:
    return [(r.student_pdf, r.page_number, tuple(r.task_codes)) for r in window._current_exam.regions]


def _draft(window, pdf: str, page: int, text: str):
    return next(d for d in window._draft_regions.values() if (d.student_pdf, d.page_number, d.typed_text) == (pdf, page, text))


def _go_to(window, student: int, page: int) -> None:
    window._go_to_extra_cursor(window._extra_sequence.index((student, page)))
    settle(window)


def test_suggestions_come_as_one_step_and_nothing_is_saved(window):
    _recognise(window)

    assert _texts(window, "Anna.pdf") == [(1, "2A"), (1, "2B"), (2, "2C")]
    assert _texts(window, "Ben.pdf") == [(1, "B"), (1, "C"), (2, "C")]
    assert window._current_exam.task_plan[0] == PlannedTask("1A", 2.0, False) and _saved(window) == []
    assert "6 Bereiche auf 4 Seiten" in window._status_var.get() and "2 Seite(n) ohne Vorschlag" in window._status_var.get()
    assert window._accept_page_button.winfo_ismapped()

    window._controller.undo()
    assert not window._draft_regions and not window._accept_page_button.winfo_manager()
    window._controller.redo()
    assert len(window._draft_regions) == 6


def test_turning_the_page_does_not_save_a_suggestion_but_enter_does(window):
    _recognise(window)
    window._select_region_by_id(_draft(window, "Anna.pdf", 1, "2A").draft_id)

    window._change_zuschnitt_page(1)
    assert _saved(window) == []

    window._change_zuschnitt_page(-1)
    window._select_region_by_id(_draft(window, "Anna.pdf", 1, "2A").draft_id)
    window._on_reading_fields_commit(None)  # Enter
    assert _saved(window) == [("Anna.pdf", 1, ("2A",))]
    assert next(task.max_points for task in window._current_exam.tasks) == 3.0  # from the typed list


def test_accepting_the_page_saves_all_in_one_step_and_goes_on(window):
    _recognise(window)

    window._on_accept_page_key(None)
    assert _saved(window) == [("Anna.pdf", 1, ("2A",)), ("Anna.pdf", 1, ("2B",))]
    assert window._current_place() == ("Anna.pdf", 2)

    window._controller.undo()
    assert _saved(window) == [] and _texts(window, "Anna.pdf") == [(1, "2A"), (1, "2B"), (2, "2C")]


def test_one_number_completes_the_letters_below_until_it_is_undone(window):
    _recognise(window)
    _go_to(window, 1, 1)

    window._accept_page()  # both numbers missing: nothing to save, the cursor waits before the "B"
    assert _saved(window) == [] and window._quick_tasks_var.get() == "B"
    assert "Aufgabennummer fehlt" in window._status_var.get()
    assert window._quick_tasks_entry.index("insert") == 0
    window._quick_tasks_entry.insert(0, "2")
    window._on_reading_fields_commit(None)

    assert _saved(window) == [("Ben.pdf", 1, ("2B",))]
    assert _texts(window, "Ben.pdf") == [(1, "2C"), (2, "2C")]
    window._accept_page()
    window._accept_page()
    assert _saved(window) == [("Ben.pdf", 1, ("2B",)), ("Ben.pdf", 1, ("2C",)), ("Ben.pdf", 2, ("2C",))]


def test_a_tick_answers_the_missing_number(window):
    _recognise(window)
    _go_to(window, 1, 1)
    window._select_region_by_id(_draft(window, "Ben.pdf", 1, "B").draft_id)

    window._task_check_boxes["1B"].invoke()

    assert _saved(window) == [("Ben.pdf", 1, ("1B",))]


def test_typed_and_moved_frames_survive_a_second_run_and_discarding(window):
    _recognise(window)
    moved, typed = _draft(window, "Anna.pdf", 1, "2B"), _draft(window, "Ben.pdf", 1, "C")
    window._change_draft(moved, (moved.student_pdf, 1, (0.0, 250.0, 500.0, 400.0)), "Bereich verschoben")
    typed.typed_text = "D"

    _recognise(window)
    assert _texts(window, "Anna.pdf") == [(1, "2A"), (1, "2B"), (2, "2C")]
    assert moved.draft_id in window._draft_regions and typed.draft_id in window._draft_regions

    window._discard_suggestions()
    assert set(window._draft_regions) == {moved.draft_id, typed.draft_id}
    window._controller.undo()
    assert len(window._draft_regions) == 6


def test_unscored_page_takes_its_suggestions_along(window):
    _recognise(window)

    window._on_unscored_switch(True)
    assert _texts(window, "Anna.pdf") == [(2, "2C")]
    window._controller.undo()
    assert len(_texts(window, "Anna.pdf")) == 3 and not window._current_exam.unscored_pages


def test_escape_stops_the_run_and_changes_nothing(window, monkeypatch):
    def endless(places, _draw, _classifier):
        while True:
            yield Progress(0, len(places), "Aufgaben erkennen")

    monkeypatch.setattr(auto, "read_places", endless)
    window._auto_button.invoke()
    settle(window)
    assert "Esc bricht ab" in window._status_var.get()

    window.root.focus_set()
    window._on_escape(None)
    assert window._auto_run is None and window._extra_mode_active and not window._draft_regions


def test_captions_tell_what_to_look_at(window, monkeypatch):
    _recognise(window)
    captions = {window._draft_caption(draft) for draft in window._draft_regions.values()}
    assert captions == {"2A", "2B", "2C", "B – Nummer fehlt", "C – Nummer fehlt"}

    draft = _draft(window, "Anna.pdf", 1, "2A")
    draft.suggestion = type(draft.suggestion)(1, draft.box, "2A", 0.5)
    assert window._draft_caption(draft) == "2A ?"
    draft.typed_text = "1A"  # the teacher's own text is no question any more
    assert window._draft_caption(draft) == "1A"


def _page_captions(window) -> set[str]:
    """The texts written into the frames of the shown page."""
    canvas = window._reading_canvas
    return {canvas.itemcget(item, "text") for item in canvas.find_withtag("region") if canvas.type(item) == "text"}


def _named(window, text: str) -> str:
    """The caption of the open frame with these tasks on Anna's first page: its own name, then the tasks."""
    return f"{_draft(window, 'Anna.pdf', 1, text).area_codes[0]} · {text}"


def test_a_frame_keeps_its_caption_when_it_is_saved(window):
    """Every frame carries its name and tasks, open or saved, and the name is the list's "Bereich" (2.10)."""
    _recognise(window)
    named = {_named(window, "2A"), _named(window, "2B")}
    assert _page_captions(window) == named

    draft = _draft(window, "Anna.pdf", 1, "2A")
    window._save_drafts([(draft, window._read_draft(draft)[0])])
    settle(window)
    (region,) = window._current_exam.regions
    assert _page_captions(window) == {frame_caption(region.assigned_area_codes, window._region_caption(region)), _named(window, "2B")}
    rows = [window._regions_tree.item(row, "values") for row in window._regions_tree.get_children()]
    listed = {f"{area.rstrip('*')} · {tasks}" for area, tasks, _page in rows}  # an open frame is "A*" in the list
    assert listed == _page_captions(window)

    window._controller.undo()
    settle(window)
    assert _page_captions(window) == named


def test_the_caption_is_name_then_tasks_and_one_alone_when_the_other_is_missing():
    assert frame_caption(["a"], "1A (2 P)") == "A · 1A (2 P)"
    assert frame_caption(["A", "b"], "1A") == "A, B · 1A"
    assert frame_caption(["C"], "") == "C"  # a new frame without tasks still says which one it is
    assert frame_caption([" "], "2A ?") == "2A ?"
    assert frame_caption([], "") == ""


def test_a_cancelled_task_list_starts_nothing(window, monkeypatch):
    monkeypatch.setattr(auto.simpledialog, "askstring", lambda *_a, **_k: None)
    window._auto_button.invoke()
    assert window._auto_run is None and not window._current_exam.task_plan


def test_task_plan_needs_points():
    assert auto.task_plan_problem("1a-c:2; 2a:3") is None
    assert "Punkte fehlen" in auto.task_plan_problem("1a-c")
    assert auto.task_plan_problem("  ")


def test_from_the_scan_to_the_frame_with_nothing_replaced(window, monkeypatch, tmp_path):
    """A PDF with an image of a written page, the real reading and the real network; the frame lies where the writing is."""
    monkeypatch.setattr(auto, "read_places", mark_reading_run.read_places)
    written = _page_image([(110, 120, "1a) Der Graph steigt"), (190, 190, "weil f wächst"), (110, 330, "b) Der Graph ist flach")], height=1754)
    png = tmp_path / "seite.png"
    Image.fromarray(written).save(png)
    document = fitz.open()
    for _number in range(3):
        document.new_page(width=595, height=842)
    document[0].insert_image(fitz.Rect(0, 0, 595, 842), filename=str(png))
    document.save(tmp_path / "exam" / "Anna.pdf")
    document.close()

    window._auto_button.invoke()
    deadline = time.monotonic() + 60
    while window._auto_run is not None and time.monotonic() < deadline:
        settle(window, 50)

    first, second = (_draft(window, "Anna.pdf", 1, text) for text in ("1A", "1B"))
    middle_of_line = 120 * 842 / 1754
    assert first.box[1] < middle_of_line < first.box[3] < second.box[3]


def test_a_damaged_page_costs_only_its_own_suggestions():
    def draw(place):
        if place[1] == 2:
            raise ValueError("kaputt")
        return np.full((600, 400), 255, dtype=np.uint8)

    run = mark_reading_run.read_places([("a.pdf", 1), ("a.pdf", 2), ("b.pdf", 1)], draw, load_classifier())
    steps = []
    while True:
        try:
            steps.append(next(run))
        except StopIteration as stop:
            pages = stop.value
            break
    assert set(pages) == {("a.pdf", 1), ("b.pdf", 1)} and pages["a.pdf", 1].page.evidence == []
    assert steps[-1] == Progress(3, 3, "Aufgaben erkennen")


def _teach(window, monkeypatch, *, answer: bool = True) -> list[str]:
    """Run "Handschrift aus bisherigen Klausuren lernen…" to its end; returns the messages shown."""
    from korrektor.adapters.gui import main_window_mark_learning as learning

    messages: list[str] = []
    monkeypatch.setattr(learning.messagebox, "askyesno", lambda _title, text, **_: messages.append(text) or answer)
    monkeypatch.setattr(learning.messagebox, "showinfo", lambda _title, text, **_: messages.append(text))
    monkeypatch.setattr(learning, "samples_from", lambda read, frames, page: [MarkSample(page, (0, "A"), b"", b"", "m") for _frame in frames[:1]])

    def read(places, _draw, _classifier):
        yield Progress(0, len(places), "Aufgaben erkennen")
        return {place: ReadPlaces(_page(place), []) for place in places}

    monkeypatch.setattr(learning, "read_places", read)
    window._menu_learn_from_exams()
    settle(window, 150)
    return messages


def test_learning_from_earlier_exams_asks_reads_and_reports(window, monkeypatch):
    repository = window.deps.mark_sample_repository
    repository.clear()
    assert _teach(window, monkeypatch) == ["Keine Klausur der Übersicht hat Einzelseiten-Bereiche."]

    _recognise(window)
    window._accept_page()
    question, report = _teach(window, monkeypatch)
    assert "1 Seite(n) aus 1 Klausur(en)" in question
    assert report.startswith("2 Bereiche gelesen, 1 Marken gelernt, 1 ohne erkennbare Marke.")
    assert len(repository.load()) == 1 and window._learn_run is None

    monkeypatch.setattr("korrektor.adapters.gui.main_window_mark_learning.messagebox.askyesno", lambda *_a, **_k: True)
    window._menu_forget_learned()
    assert repository.load() == []


def test_declining_the_question_reads_nothing(window, monkeypatch):
    window.deps.mark_sample_repository.clear()
    _recognise(window)
    window._accept_page()

    assert len(_teach(window, monkeypatch, answer=False)) == 1
    assert window.deps.mark_sample_repository.load() == []


def test_closing_the_exam_learns_from_what_is_saved_then(window, monkeypatch):
    from korrektor.adapters.gui import main_window_mark_learning as learning

    monkeypatch.setattr(learning, "samples_from", lambda read, frames, page: [MarkSample(page, (0, "A"), b"", b"", "m") for _frame in frames])
    repository = window.deps.mark_sample_repository
    repository.clear()
    _recognise(window)
    window._accept_page()
    window._learn_from_open_exam()
    assert len(repository.load()) == 2

    window._controller.undo()  # the regions are gone, so is what they taught
    window._learn_from_open_exam()
    assert repository.load() == []
