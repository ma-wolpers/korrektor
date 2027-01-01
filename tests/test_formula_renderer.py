r"""formula_renderer: Blattwerk's ``$…$``/``$$…$$`` sources as pictures for a text line (no Tk)."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from korrektor.infrastructure.rendering.formula_renderer import render_formula

BLACK = "#000000"


def test_display_formulas_have_large_fractions():
    assert render_formula(r"$$\frac{1}{2}$$", 14.0, BLACK).height_px > render_formula(r"$\frac{1}{2}$", 14.0, BLACK).height_px


@pytest.mark.parametrize("source", [
    r"$$f'(x)=3x^2-\frac{1}{2}x \le 0{,}5$$", r"$\vec{a}=3\,\text{cm}$", r"$$\int_0^1 x\,dx$$", r"$\lim_{x \to 0} \sqrt[3]{x}$",
    r"$\mathbb{R}\setminus\{0\}$", r"$\lvert x\rvert \implies y \iff z$", r"$90^\circ$", r"$\overline{AB} \parallel g$",
])
def test_usual_school_formulas_are_set(source):
    formula = render_formula(source, 13.3, BLACK)
    assert formula is not None
    assert Image.open(io.BytesIO(formula.png)).size == (formula.width_px, formula.height_px)


@pytest.mark.parametrize("source", [r"$\begin{pmatrix}1\\2\end{pmatrix}$", r"$\frac{$", "$}$", "$$$$", "$ $", r"$\unbekannt$", "$", ""])
def test_what_cannot_be_set_gives_no_picture(source):
    assert render_formula(source, 13.3, BLACK) is None


def test_a_decimal_comma_leaves_no_gap():
    number = render_formula("$2,5$", 40.0, BLACK)
    assert number.width_px == pytest.approx(render_formula("$2.5$", 40.0, BLACK).width_px, abs=1)
    assert number.width_px < render_formula("$2, 5$", 40.0, BLACK).width_px - 3


def test_depth_is_the_part_below_the_baseline():
    assert render_formula("$x$", 40.0, BLACK).depth_px in (0, 1)
    assert render_formula(r"$\frac{1}{2}$", 40.0, BLACK).depth_px > 5
    assert render_formula(r"$\cdot$", 40.0, BLACK).depth_px < 0


def test_size_and_colour_follow_the_text():
    small, large = render_formula("$$x+1$$", 13.0, "#1d4ed8"), render_formula("$$x+1$$", 26.0, "#1d4ed8")
    assert large.width_px == pytest.approx(2 * small.width_px, abs=3)
    image = Image.open(io.BytesIO(large.png))
    assert {pixel[:3] for _count, pixel in image.getcolors() if pixel[3]} == {(0x1D, 0x4E, 0xD8)}
