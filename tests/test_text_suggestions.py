"""Texts suggested while writing on the page: which ones, in which order, and what picking one does."""

from __future__ import annotations

from dataclasses import replace

import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, correction  # noqa: F401  (fixture)

from bw_gui.testing.keys import press_key
from korrektor.core.domain.live_text import LIVE_POINTS, LiveValue
from korrektor.core.domain.models import PdfAnnotation
from korrektor.core.domain.text_suggestions import suggested_texts

PDFS = {"Anna.pdf", "Ben.pdf", "Cem.pdf"}
WRITING = PdfAnnotation("neu", "Anna.pdf", 1, "text", "", "#d62828", 200, 170, task_code="1A")


def _mark(content: str, pdf: str = "Ben.pdf", task: str = "1A", **fields) -> PdfAnnotation:
    _mark.count += 1
    values = {"annotation_type": "text"} | fields
    return PdfAnnotation(f"m{_mark.count}", pdf, 1, content=content, color_hex="#d62828", x=0, y=0, task_code=task, **values)


_mark.count = 0


def _suggested(marks, typed: str = "", writing: PdfAnnotation = WRITING) -> list[str]:
    return suggested_texts(marks, writing, typed, PDFS)


def test_the_same_task_in_other_works_comes_first_then_this_work_then_other_tasks():
    marks = [_mark("Andere Aufgabe", task="2") for _ in range(6)]
    marks += [_mark("Hier", "Anna.pdf"), _mark("Hier", "Anna.pdf"), _mark("Dort")]
    assert _suggested(marks) == ["Dort", "Hier", "Andere Aufgabe"]


def test_frequent_texts_come_first_and_among_equals_the_one_written_last():
    marks = [_mark("Alt"), _mark("Oft"), _mark("Oft", "Cem.pdf"), _mark("Neu")]
    assert _suggested(marks) == ["Oft", "Neu", "Alt"]


def test_a_text_pressed_through_counts_once():
    through = [_mark("Durchgedrückt", pdf, sync_group_id="g") for pdf in sorted(PDFS)]
    assert _suggested([_mark("Zweimal"), _mark("Zweimal"), *through]) == ["Zweimal", "Durchgedrückt"]


def test_a_text_stands_there_once_at_its_best_place():
    assert _suggested([_mark("Einheit", task="2"), _mark("Einheit", "Anna.pdf"), _mark("Einheit"), _mark("Rest", task="2")]) == ["Einheit", "Rest"]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("ein", ["Einheit fehlt", "Hier fehlt eine\nEinheit"]),
        ("fehlt ei", ["Hier fehlt eine\nEinheit"]),
        ("eine einh", ["Hier fehlt eine\nEinheit"]),
        ("heit", []),
        ("einheit fehlt", []),
        ("$x", ["$x^2$ falsch"]),
    ],
)
def test_what_is_typed_must_begin_a_word(typed, expected):
    marks = [_mark("Hier fehlt eine\nEinheit"), _mark("Einheit fehlt"), _mark("$x^2$ falsch")]
    assert _suggested(marks, typed) == expected


def test_only_typed_texts_of_current_persons_count_and_never_the_text_itself():
    own = replace(WRITING, content="Selbst", sync_group_id="g")
    marks = [
        own, _mark("Selbst", sync_group_id="g"), _mark("✓", annotation_type="symbol"),
        _mark("3 / 4", live_value=LiveValue(LIVE_POINTS, "1A")), _mark("Entfernt", "Weg.pdf"),
    ]  # fmt: skip
    assert _suggested(marks, writing=own) == []


def test_results_on_the_whole_page_are_a_task_of_their_own():
    marks = [_mark("Zur Aufgabe"), _mark("Zur Aufgabe"), _mark("Zum Ergebnis", task="", page_level=True)]
    assert _suggested(marks, writing=replace(WRITING, task_code="", page_level=True)) == ["Zum Ergebnis", "Zur Aufgabe"]


# -- in the correction -------------------------------------------------------------------


@pytest.fixture
def writing(correction):  # noqa: F811
    """The text tool is chosen, and two texts stand on other works; a private comment is stored too."""
    pdf = next(student.pdf_filename for student in correction._current_exam.students if student.pdf_filename != "Anna.pdf")
    _add_marks(correction, _mark("Einheit fehlt", pdf, region_id="sup"), _mark(("Lange Bemerkung " * 6).strip(), pdf, region_id="sup"))
    correction._current_exam.task_comments = {"s": {"1A": "Privat"}}
    correction._set_correction_marker_tool("text")
    Mouse(correction).click((140.0, 130.0))
    return correction


def _list(window):
    return window._mark_text_editor.suggestions


def test_a_new_text_shows_the_texts_of_the_exam_and_a_long_one_whole_beside_the_list(writing):
    long, short = _list(writing).items
    assert (short.label, short.value, short.detail_text) == ("Einheit fehlt", "Einheit fehlt", "")
    assert long.label.endswith("…") and long.detail_text == long.value == ("Lange Bemerkung " * 6).strip()


def test_a_picked_text_is_saved_only_when_the_text_is_done(writing):
    editor, before = writing._mark_text_editor, len(writing._current_exam.pdf_annotations)
    press_key(editor.field.text, "Down")
    press_key(editor.field.text, "Down")
    press_key(editor.field.text, "Return")
    assert editor.is_open and editor.field.get() == "Einheit fehlt" and not _list(writing).visible
    assert len(writing._current_exam.pdf_annotations) == before
    press_key(editor.field.text, "Return", state=0x4)
    assert not editor.is_open
    assert [mark.content for mark in writing._current_exam.pdf_annotations[before:]] == ["Einheit fehlt"]


def test_escape_closes_the_list_then_the_text_and_never_the_correction(writing):
    editor = writing._mark_text_editor
    press_key(editor.field.text, "Escape")
    assert editor.is_open and not _list(writing).visible
    press_key(editor.field.text, "Escape")
    assert not editor.is_open and writing._correction_mode_active


def test_a_click_beside_the_text_ends_it_although_the_list_is_open(writing):
    writing._mark_text_editor.field.set("Ein")
    writing.root.update()
    assert _list(writing).visible
    Mouse(writing).click((200.0, 200.0))
    assert not writing._mark_text_editor.is_open and not _list(writing).visible
    assert writing._current_exam.pdf_annotations[-1].content == "Ein"
