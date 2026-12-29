"""The light background of a text: how it is drawn, stamped into the PDF, and switched in the correction."""

from __future__ import annotations

from dataclasses import replace

import fitz
import numpy
import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)

from korrektor.core.domain.mark_colors import TEXT_PAPER_OPACITY
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.pdf.mark_stamps import add_mark_stamp
from korrektor.infrastructure.rendering import mark_renderer
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle, clear_mark_caches, render_mark, render_mark_image

PAPER_ALPHA = round(255 * TEXT_PAPER_OPACITY)
STYLE = MarkStyle("text", "Einheit fehlt", "#d62828", 20.0)


def _pixels(style: MarkStyle) -> numpy.ndarray:
    return numpy.asarray(render_mark_image(style, 3.0)).astype(int)


def test_the_text_stays_as_it_is_and_what_was_transparent_becomes_paper():
    plain, papered = _pixels(STYLE), _pixels(replace(STYLE, text_paper=True))
    assert plain.shape == papered.shape  # so the letters stay where they were typed
    empty, ink = plain[..., 3] == 0, plain[..., 3] == 255
    assert empty.any() and (papered[empty] == [255, 255, 255, PAPER_ALPHA]).all()
    assert ink.any() and (papered[ink] == plain[ink]).all()


def test_the_background_turns_with_the_text_and_leaves_no_dark_corner():
    turned = _pixels(replace(STYLE, text_paper=True, rotation_deg=30.0))
    assert (turned[0, 0] == [255, 255, 255, 0]).all()
    faint = turned[turned[..., 3] < PAPER_ALPHA]
    assert (faint[:, :3].min(axis=1) >= 250).all()


def test_switching_the_background_needs_no_new_typesetting(monkeypatch):
    clear_mark_caches()
    render_mark(STYLE, 3.0)
    monkeypatch.setattr(mark_renderer, "_render_text", lambda *_args, **_kwargs: pytest.fail("set again"))
    render_mark(replace(STYLE, text_paper=True), 3.0)


@pytest.mark.parametrize("rotation", [0.0, 30.0])
def test_in_the_pdf_writing_below_fades_and_no_grey_line_surrounds_it(rotation):
    document = fitz.open()
    page = document.new_page(width=300, height=240)
    page.draw_rect(fitz.Rect(0, 0, 150, 240), color=None, fill=(0, 0, 0))  # black on the left, white on the right
    mark = PdfAnnotation("a", "S.pdf", 1, "text", "nn", "#ffffff", 150.0, 120.0, font_size=40.0, rotation_deg=rotation, text_paper=True)
    add_mark_stamp(page, mark)
    pix = page.get_pixmap(matrix=fitz.Matrix(4, 4), alpha=False)
    grey = numpy.frombuffer(pix.samples, numpy.uint8).reshape(pix.height, pix.width, pix.n)[..., 0].astype(int)
    assert grey[:, 604:].min() >= 250  # white text on white paper on a white page: nothing to be seen, no edge either
    left = grey[:, :596]
    assert abs(numpy.median(left[left > 128]) - 255 * TEXT_PAPER_OPACITY) <= 4


# -- the box in the drawer "Text" ------------------------------------------------


def _text(name: str, **fields) -> PdfAnnotation:
    values = {"task_code": "1A", "region_id": "sup", "font_size": 20.0} | fields
    return PdfAnnotation(name, "Anna.pdf", 1, "text", "Gut", "#d62828", 200, 170, **values)


def _select(window, *names: str) -> None:
    window._mark_selection.select(*names)
    window._render_correction_annotations()


@pytest.fixture(autouse=True)
def _open_text_drawer(request):
    """The box is there while the drawer is open."""
    if "correction" in request.fixturenames:
        request.getfixturevalue("correction")._tool_bar.open_drawer("text")


def _box(window) -> tuple[bool, bool]:
    return bool(window._text_paper_var.get()), window._text_paper_box.is_mixed()


def test_the_box_changes_the_selected_texts_in_one_step_and_leaves_symbols_alone(correction):
    _add_marks(correction, _text("t"), _text("u", text_paper=True), replace(_text("s"), annotation_type="symbol", content="✓"))
    _select(correction, "t", "u", "s")
    assert _box(correction) == (False, True)  # only one of the two texts has it
    steps = len(correction.deps.undo_history._undo_stack)
    correction._text_paper_box.invoke()
    assert _box(correction) == (True, False)
    assert [_saved_mark(correction, name).text_paper for name in "tus"] == [True, True, False]
    assert len(correction.deps.undo_history._undo_stack) == steps + 1
    correction._text_paper_box.invoke()
    assert not _saved_mark(correction, "t").text_paper


def test_the_box_shows_the_selected_text_and_otherwise_what_a_new_one_gets(correction):
    _add_marks(correction, _text("t", text_paper=True))
    correction._on_text_paper_ticked(False)
    _select(correction)
    assert _box(correction) == (False, False)
    _select(correction, "t")
    assert _box(correction) == (True, False)
    _select(correction)
    assert _box(correction) == (False, False)


def test_a_new_text_gets_it_also_if_ticked_while_typing(correction):
    correction._on_text_paper_ticked(False)
    correction._set_correction_marker_tool("text")
    Mouse(correction).click((140.0, 130.0))
    correction._mark_text_editor.field.set("Einheit")
    correction._tool_bar.open_drawer("text")
    correction._text_paper_box.invoke()
    (typed,) = correction._current_exam.pdf_annotations
    assert typed.content == "Einheit" and typed.text_paper and not correction._mark_text_editor.is_open

    Mouse(correction).click((140.0, 230.0))
    correction._mark_text_editor.field.set("Rechenweg")
    correction._mark_text_editor.commit()
    assert correction._current_exam.pdf_annotations[-1].text_paper
    correction._set_correction_marker_tool("check")
    Mouse(correction).click((300.0, 230.0))
    assert not correction._current_exam.pdf_annotations[-1].text_paper  # a symbol never has one
    correction._on_text_paper_ticked(False)
