"""The character model of the automatic Zuschnitt: calculation, scores and what it reads on invented lines."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.components import find_components
from korrektor.infrastructure.imaging.mark_candidates import cut_strip, find_candidates, writing_mask
from korrektor.infrastructure.imaging.mark_classifier import KINDS, LETTERS, NUMBERS, MarkReading, _convolve, load_classifier
from tools.autozuschnitt.drawn_characters import GERMAN_SHAPES, STROKES, smooth


def _strip(text: str, *, drawn: bool = False) -> np.ndarray:
    """A line start as the model sees it: printed, or drawn from the strokes of `drawn_characters` like handwriting."""
    image = Image.new("L", (500, 100))
    draw = ImageDraw.Draw(image)
    if drawn:
        x = 40.0
        for character in text:
            shape = GERMAN_SHAPES[character][0][1] if character in GERMAN_SHAPES else STROKES[character]
            for line in shape:
                draw.line([(x + 30 * px, 65 + 30 * py) for px, py in smooth(line)], fill=255, width=3, joint="curve")
            x += 30 * max(px for line in shape for px, _py in line) + 7
    else:
        draw.text((40, 50), text, fill=255, font=ImageFont.load_default(40), anchor="lm")
    strength = np.asarray(image)
    mask = writing_mask(strength)
    first = min(find_candidates(mask, find_components(mask), 29.0), key=lambda c: c.x)
    return cut_strip(strength, first)


def test_convolution_matches_the_definition():
    rng = np.random.default_rng(1)
    images, weight, bias = rng.normal(size=(2, 6, 7, 3)), rng.normal(size=(3, 3, 3, 4)), rng.normal(size=4)

    result = _convolve(images, weight, bias, (1, 1))

    padded = np.pad(images, ((0, 0), (1, 1), (1, 1), (0, 0)))
    expected = np.maximum((padded[1, 2:5, 3:6, :, None] * weight).sum(axis=(0, 1, 2)) + bias, 0)
    assert result.shape == (2, 6, 7, 4)
    assert result[1, 2, 3] == pytest.approx(expected)


def test_score_adds_what_is_written_and_nothing_else():
    reading = MarkReading(np.log([0.1, 0.2, 0.3, 0.4]), np.log(np.full(NUMBERS, 0.05)), np.log(np.full(len(LETTERS), 0.1)), np.zeros(1))

    assert np.exp(reading.score(0, "")) == pytest.approx(0.1)
    assert np.exp(reading.score(2, "")) == pytest.approx(0.2 * 0.05)
    assert np.exp(reading.score(0, "C")) == pytest.approx(0.3 * 0.1)
    assert np.exp(reading.score(2, "C")) == pytest.approx(0.4 * 0.05 * 0.1)
    assert reading.score(NUMBERS + 1, "") == reading.score(0, "Z") == -np.inf


def test_all_written_forms_together_have_probability_one():
    (reading,) = load_classifier().read([_strip("2a) Text")])
    forms = [(number, letter) for number in range(NUMBERS + 1) for letter in ("", *LETTERS)]

    assert reading.kind.shape == (KINDS,)
    assert sum(np.exp(reading.score(*form)) for form in forms) == pytest.approx(1.0, abs=1e-3)


@pytest.mark.parametrize(
    ("text", "written"),
    [("4.)", (4, "")), ("1)", (1, "")), ("9)", (9, "")), ("4b)", (4, "B")), ("a)", (0, "A")), ("b)", (0, "B")), ("+4=9", (0, ""))],
)
def test_clear_marks_are_read(text, written):
    """Handwriting only: the model has never seen print and need not read it."""
    (reading,) = load_classifier().read([_strip(text, drawn=True)])
    forms = [(number, letter) for number in range(NUMBERS + 1) for letter in ("", *LETTERS)]

    assert max(forms, key=lambda form: reading.score(*form)) == written


def test_many_strips_are_read_in_order():
    strips = [_strip("a) Text"), np.zeros((tuning.STRIP_HEIGHT, tuning.STRIP_WIDTH), np.uint8)] * 20

    readings = load_classifier().read(strips)

    assert len(readings) == 40
    assert np.allclose(readings[0].kind, readings[38].kind, atol=1e-4)
    assert load_classifier().read([]) == []
