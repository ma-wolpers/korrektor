r"""formula_source: LaTeX -> matplotlib mathtext, for one formula and inside a comment (pure)."""

from __future__ import annotations

import pytest

from korrektor.core.domain.formula_source import mathtext_comment, mathtext_source


@pytest.mark.parametrize(("source", "expected"), [
    (r"$x^2$", r"$x^2$"),
    (r"$$x^2$$", r"$x^2$"),
    ("$$a\n  = b$$", r"$a = b$"),
    (r"$a \le b \ge c \leq d$", r"$a \leq b \geq c \leq d$"),
    (r"$\left(x\right)$", r"$\left(x\right)$"),
    (r"$\bigl(x\bigr)$", r"$(x)$"),
    (r"$\frac12+\sqrt2$", r"$\frac{1}{2}+\sqrt{2}$"),
    (r"$\frac{1}{2}$", r"$\frac{1}{2}$"),
    (r"$2,5$", r"$2{,}5$"),
    (r"$x=-12,75\,\text{cm}$", r"$x=-12{,}75\,\text{cm}$"),
    (r"$3\,2,5+x^{0,5}$", r"$3\,2{,}5+x^{0{,}5}$"),
    (r"$(2,5 | 3,5)$", r"$(2{,}5 | 3{,}5)$"),
])
def test_source_is_translated_for_mathtext(source, expected):
    assert mathtext_source(source) == expected


@pytest.mark.parametrize("source", [r"$2{,}5$", r"$2, 5$", r"$1,2,3$", r"$12,34,56$", r"$a,b$", r"$x_1,2$", r"$2.5$"])
def test_only_a_comma_inside_one_number_is_a_decimal_comma(source):
    assert mathtext_source(source) == source


def test_display_formulas_get_large_outer_fractions_only():
    assert mathtext_source(r"$$\frac{\frac{1}{2}}{3}+x^{\frac{1}{2}}+\tfrac12$$") == r"$\dfrac{\frac{1}{2}}{3}+x^{\frac{1}{2}}+\frac{1}{2}$"
    assert mathtext_source(r"$$\{\frac{1}{2}\}$$") == r"$\{\dfrac{1}{2}\}$"


@pytest.mark.parametrize(("text", "expected"), [
    (r"nur $x \le 3$, nicht $$\frac12$$!", r"nur $x \leq 3$, nicht $\dfrac{1}{2}$!"),
    (r"Es sind $2,5$ und nicht 3,5.", r"Es sind $2{,}5$ und nicht 3,5."),
    (r"$a$$b \ge 1$", r"$a$$b \geq 1$"),
    (r"\$5 \le $x \le 1$", r"\$5 \le $x \leq 1$"),
])
def test_only_the_formulas_of_a_comment_are_translated(text, expected):
    assert mathtext_comment(text) == expected


@pytest.mark.parametrize("text", ["Gut!", "kostet 5$", r"kostet \$5 \le \$6", "$$", "$$$$", "5$ und\n6$", "aus $a=1$ folgt $ b^2 = 2 $", r"\le ohne Formel"])
def test_a_comment_without_differences_stays_as_typed(text):
    assert mathtext_comment(text) == text
