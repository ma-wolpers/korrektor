"""Fonts of texts: one look on screen, in the field and in the PDF, no lost characters, nothing changed unasked."""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from korrektor.core.domain.mark_factory import new_mark
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.models import PdfAnnotation
from korrektor.core.domain.text_fonts import STANDARD_TEXT_FONT, TEXT_FONTS, offered_text_font, text_font_name
from korrektor.infrastructure.rendering import mark_fonts, mark_renderer
from korrektor.infrastructure.rendering.mark_renderer import EXPORT_PX_PER_PT, MarkStyle, render_for_export, render_mark, render_mark_image
from korrektor.infrastructure.rendering.matplotlib_loader import matplotlib_kit

pytestmark = pytest.mark.skipif(not mark_fonts.USES_SEGOE, reason="Windows fonts only")
RED = "#d62828"


def _style(text: str, font: str = STANDARD_TEXT_FONT, size: float = 20.0) -> MarkStyle:
    return MarkStyle("text", text, RED, size, text_font=font)


def _mark(font: str = STANDARD_TEXT_FONT, content: str = "Gut") -> PdfAnnotation:
    return new_mark(MarkKind.TEXT, content, page_number=1, color_hex=RED, x=1.0, y=2.0, text_font=font)


@pytest.fixture
def without_fonts(monkeypatch, tmp_path: Path):
    """A computer that has only the standard font."""
    monkeypatch.setattr(mark_fonts, "_WINDOWS_FONTS", tmp_path)
    mark_fonts.text_font.cache_clear()
    mark_renderer.clear_mark_caches()
    yield
    mark_fonts.text_font.cache_clear()
    mark_renderer.clear_mark_caches()


def test_texts_in_the_standard_font_look_as_before(monkeypatch):
    """Drawn once by the font's file name, as all texts were before one could choose."""
    texts = ("Prüfen: → 3 cm²\nzweite Zeile", "Prüfen $x^2$ gut")
    now = [render_mark(_style(text), 2.0).png for text in texts]
    mark_renderer.clear_mark_caches()
    monkeypatch.setattr(mark_renderer, "font_properties", lambda paths, size: matplotlib_kit().FontProperties(fname=paths[0], size=size))
    assert [render_mark(_style(text), 2.0).png for text in texts] == now
    mark_renderer.clear_mark_caches()


def test_the_font_is_in_the_file_only_if_it_was_chosen():
    assert "text_font" not in _mark().to_dict()
    assert PdfAnnotation.from_dict(_mark("georgia").to_dict()).text_font == "georgia"
    assert offered_text_font("georgia") == "georgia" and offered_text_font("neu") == offered_text_font(None) == STANDARD_TEXT_FONT


@pytest.mark.parametrize("key", TEXT_FONTS)
def test_every_font_is_there_and_the_field_writes_in_the_same_one(key):
    assert mark_fonts.missing_text_fonts([_mark(key)]) == []
    family, bold = mark_fonts.text_font_family(key)
    assert family.startswith(TEXT_FONTS[key])
    assert bold == (key not in (STANDARD_TEXT_FONT, "ink_free"))


def test_each_font_looks_different_and_the_preview_is_the_pdf():
    assert len({render_mark(_style("Rechenweg", key), 2.0).png for key in TEXT_FONTS}) == len(TEXT_FONTS)
    mark = _mark("georgia", "Rechenweg")
    assert render_for_export(mark).png == render_mark(MarkStyle.of(mark), EXPORT_PX_PER_PT).png != render_for_export(_mark(content="Rechenweg")).png


@pytest.mark.parametrize("key", ["georgia", "ink_free", STANDARD_TEXT_FONT])
@pytest.mark.parametrize("text", ["Also → ≤ ✓ ∅", "Also → ≤ ✓ und $x^2$", "✓$x$→$y$"])
def test_no_character_is_lost_in_any_font(key, text, caplog):
    """matplotlib puts a box with a picture for a character no font has, and only warns about it."""
    mark_renderer.clear_mark_caches()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        render_mark(_style(text, key), 2.0)
    assert not caplog.records


def test_a_missing_character_comes_from_the_standard_font():
    replaced, own = (render_mark(_style("→", key), 8.0) for key in ("georgia", STANDARD_TEXT_FONT))
    assert (replaced.width_px, replaced.height_px) == pytest.approx((own.width_px, own.height_px), abs=1)


def test_the_letters_of_the_thin_font_are_drawn_stronger(monkeypatch):
    def ink() -> int:
        return sum(render_mark_image(_style("Rechenweg", "ink_free"), 4.0).getchannel("A").tobytes())

    strong = ink()
    monkeypatch.setattr(mark_fonts, "_STROKE_EM", {})
    mark_fonts.text_font.cache_clear()
    mark_renderer.clear_mark_caches()
    assert strong > 1.4 * ink()
    mark_fonts.text_font.cache_clear()
    mark_renderer.clear_mark_caches()


def test_a_font_this_computer_lacks_is_named_and_replaced(without_fonts):
    marks = [_mark("georgia"), _mark("georgia"), _mark("neu"), _mark(), new_mark(MarkKind.SYMBOL, "✓", page_number=1, color_hex=RED, x=1.0, y=2.0)]
    assert mark_fonts.missing_text_fonts(marks) == ["Georgia", "neu"] and text_font_name("neu") == "neu"
    assert render_mark(_style("Gut", "georgia"), 2.0).png == render_mark(_style("Gut"), 2.0).png
    assert marks[0].text_font == "georgia"
