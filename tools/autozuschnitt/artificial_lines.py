"""Artificial starts of handwritten lines with known marks: the training pictures of the character model.

A line is put together from the characters of *one* NIST writer
(`glyphs.GlyphStore`), so size, pen and habits fit together, and drawn strokes
for what the database does not have: brackets, signs, circles, underlines, the
German ``1`` with its upstroke and ``7`` with its bar, the dots of ä, ö, ü.
Neighbouring lines and remains of squared paper are added.

The finished picture runs through the program's own `find_candidates` and
`cut_strip`; whatever these get wrong on real pages (cut-off strokes, uneven
size), the model sees in training as well.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from korrektor.infrastructure.imaging.components import find_components
from korrektor.infrastructure.imaging.mark_candidates import cut_strip, find_candidates, writing_mask
from tools.autozuschnitt.drawn_characters import GERMAN_SHAPES, STROKES, smooth
from tools.autozuschnitt.glyphs import GlyphStore
from tools.autozuschnitt.line_texts import CIRCLED, RAISED, filler, mark_text, plain_line

_UNIT = 34.0
"""Height of a digit in pixels while a line is put together; the strips show it at 18."""
_BASELINE = 2.9
_LINE_HEIGHT = 5.2
_LINE_WIDTH = 18.5
"""Canvas in digit heights: baseline of the main line, height and width."""
_DESCENDERS = frozenset("gjpqy")
_UMLAUTS = {"ä": "a", "ö": "o", "ü": "u", "Ä": "A", "Ö": "O", "Ü": "U"}


@dataclass(frozen=True)
class Example:
    """One training picture: strip, number (1-20, 0 = none) and letter (1-10, 0 = none); both 0 = no mark."""

    strip: np.ndarray
    number: int
    letter: int


class _Hand:
    """One writer with one mood: draws texts onto a canvas and remembers where every character starts."""

    def __init__(self, rng: np.random.Generator, store: GlyphStore, writer: int, others: list[int]) -> None:
        self._rng, self._store, self._others = rng, store, others
        self._rows = store.characters(writer)
        self._zoom = _UNIT / store.digit_height(writer)
        self._pen = float(rng.uniform(1.8, 5.2))
        self._thicker = int(rng.choice((0, 0, 0, 1, 2)))
        self._gap = float(rng.normal(0.07, 0.07) if rng.random() < 0.65 else rng.uniform(-0.12, 0.0))  # else joined writing
        self._space = float(rng.uniform(0.35, 1.0))
        self._slant = float(rng.normal(0.0, 0.12))
        self._german = rng.random() < 0.8
        self._shapes = self._own_shapes() if self._german else {}
        self._wobble = float(rng.uniform(0.01, 0.06))
        self.canvas = Image.new("L", (round(_LINE_WIDTH * _UNIT), round(_LINE_HEIGHT * _UNIT)))

    def _own_shapes(self) -> dict[str, tuple]:
        """Which characters this hand writes in a shape learned at a German school."""
        chosen = {}
        for character, shapes in GERMAN_SHAPES.items():
            number = int(self._rng.choice(len(shapes) + 1, p=[*(share for share, _s in shapes), 1 - sum(share for share, _s in shapes)]))
            if number < len(shapes):
                chosen[character] = shapes[number][1]
        return chosen

    def _strokes(self, lines, x: float, y: float, scale: float = 1.0) -> float:
        """Draw polylines (digit heights) with this pen; returns the width used in pixels."""
        draw = ImageDraw.Draw(self.canvas)
        stretch = _UNIT * scale * self._rng.uniform(0.85, 1.15)
        right = 0.0
        for line in lines:
            moved = tuple((px + self._rng.normal(0, 0.03), py + self._rng.normal(0, 0.03)) for px, py in line)
            points = [(x + (px - self._slant * py) * stretch, y + py * stretch) for px, py in (smooth(moved) if len(moved) > 3 else moved)]
            draw.line(points, fill=255, width=max(2, round(self._pen)), joint="curve")
            right = max(right, max(px for px, _py in points) - x)
        return right + self._pen / 2

    def _glyph(self, character: str) -> Image.Image | None:
        """A sample of the character by this writer, else by another one."""
        rows = self._rows.get(character)
        for _ in range(0 if rows else 20):
            rows = self._store.characters(self._others[int(self._rng.integers(len(self._others)))]).get(character)
            if rows:
                break
        if not rows:
            return None
        ink = self._store.glyph(rows[int(self._rng.integers(len(rows)))])
        image = Image.fromarray(np.pad(ink, 4).astype(np.uint8) * 255)
        if self._thicker:
            image = image.filter(ImageFilter.MaxFilter(3 if self._thicker == 1 else 5))
        return image

    def _character(self, character: str, x: float, y: float, scale: float) -> float:
        """Draw one character with its lower edge on the baseline ``y``; returns its width."""
        dots = character in _UMLAUTS
        character = _UMLAUTS.get(character, character)
        if character in STROKES and (character != "1" or self._german):
            return self._strokes(STROKES[character], x, y, scale)
        if character in self._shapes:
            return self._strokes(self._shapes[character], x, y, scale)
        glyph = self._glyph({"ß": "B"}.get(character, character))
        if glyph is None:
            return 0.3 * _UNIT
        zoom = self._zoom * scale * self._rng.uniform(0.92, 1.08)
        width, height = max(2, round(glyph.width * zoom * self._rng.uniform(0.92, 1.08))), max(2, round(glyph.height * zoom))
        glyph = glyph.resize((width, height), Image.Resampling.BILINEAR)
        sink = 0.38 * height if character in _DESCENDERS else self._rng.normal(0, 0.04) * _UNIT
        if character == "f" and self._rng.random() < 0.3:
            sink = 0.25 * height
        top = round(y + sink - height + 4 * zoom)
        left = round(x - 4 * zoom)
        area = (left, top, left + width, top + height)
        self.canvas.paste(Image.fromarray(np.maximum(np.asarray(self.canvas.crop(area)), np.asarray(glyph))), area)
        if character == "7" and self._german and self._rng.random() < 0.6:
            self._strokes((((0.1, -0.5), (0.55, -0.53)),), x, y, scale)
        if dots:
            self._strokes((((0.1, 0.0), (0.12, 0.04)), ((0.32, 0.0), (0.34, 0.04))), x, top - 0.08 * _UNIT, scale)
        return width - 8 * zoom

    def write(self, text: str, x: float, y: float, scale: float = 1.0) -> list[float]:
        """Write ``text`` from ``x`` on; returns the left edge of every character and, last, the end of the text."""
        starts: list[float] = []
        small = circle_from = None
        for position, character in enumerate(text):
            starts.append(x)
            if character == " ":
                x += self._space * _UNIT * self._rng.uniform(0.7, 1.4) * scale
            elif character == RAISED:
                small = position + 1
            elif character == CIRCLED:
                x += 0.35 * _UNIT
                circle_from = starts[-1]
            else:
                raised = small == position
                width = self._character(character, x, y - (0.65 * _UNIT if raised else 0) + self._rng.normal(0, self._wobble) * _UNIT, scale * (0.6 if raised else 1))
                x += width + (self._gap + self._rng.normal(0, 0.03)) * _UNIT * scale + 1
                if circle_from is not None and not text[position + 1 : position + 2].isdigit():
                    self._circle(circle_from, x, y)
                    x += 0.35 * _UNIT
                    circle_from = None
            if x > self.canvas.width:
                break
        starts += [x] * (len(text) + 1 - len(starts))
        return starts

    def _circle(self, left: float, right: float, y: float) -> None:
        """A wobbly circle around what was written between ``left`` and ``right``."""
        middle, radius = (left + right + 0.25 * _UNIT) / 2, max((right - left) / 2 + 0.15 * _UNIT, 0.75 * _UNIT)
        turn = np.linspace(0, 2 * np.pi * self._rng.uniform(0.93, 1.05), 24) + self._rng.uniform(0, 6)
        wobble = 1 + self._rng.normal(0, 0.03) * np.sin(2 * turn)
        points = list(zip(middle + radius * wobble * np.cos(turn), y - 0.48 * _UNIT + 0.8 * _UNIT * wobble * np.sin(turn)))
        ImageDraw.Draw(self.canvas).line(points, fill=255, width=max(2, round(self._pen)), joint="curve")

    def underline(self, left: float, right: float, y: float) -> None:
        """Underline a heading, sometimes twice."""
        for count in range(1 if self._rng.random() < 0.8 else 2):
            low = (0.18 + 0.15 * count + self._rng.uniform(0, 0.25)) * _UNIT
            points = [(left - self._rng.uniform(0, 0.3) * _UNIT, y + low), ((left + right) / 2, y + low + self._rng.normal(0, 3)), (right, y + low + self._rng.normal(0, 5))]
            ImageDraw.Draw(self.canvas).line(points, fill=255, width=max(2, round(self._pen)), joint="curve")

    def punch_mark(self, x: float, y: float) -> None:
        """What a punched hole or the edge of the sheet leaves in a scan: a short upright line or arc."""
        bend, height = self._rng.uniform(-0.15, 0.15), self._rng.uniform(0.3, 0.7)
        points = [(x, y - (0.45 + height / 2) * _UNIT), (x + bend * _UNIT, y - 0.45 * _UNIT), (x, y - (0.45 - height / 2) * _UNIT)]
        ImageDraw.Draw(self.canvas).line(points, fill=int(self._rng.integers(90, 255)), width=int(self._rng.integers(1, 5)), joint="curve")

    def scribble(self, x: float, y: float) -> None:
        """Something crossed out so thoroughly that it cannot be read."""
        count = int(self._rng.integers(6, 25))
        points = [(x + self._rng.uniform(0, 2.5) * _UNIT, y - self._rng.uniform(-0.1, 1.0) * _UNIT) for _ in range(count)]
        ImageDraw.Draw(self.canvas).line(points, fill=255, width=max(2, round(self._pen)), joint="curve")


def _scanned(rng: np.random.Generator, canvas: Image.Image, digit: float) -> np.ndarray:
    """The canvas as `writing_ink` would deliver it: digits ``digit`` px high, uneven ink, remains of the squares."""
    zoom = digit / _UNIT
    turned = canvas.rotate(float(rng.normal(0, 1.2)), Image.Resampling.BILINEAR) if rng.random() < 0.7 else canvas
    small = turned.resize((round(canvas.width * zoom), round(canvas.height * zoom)), Image.Resampling.BOX)
    if rng.random() < 0.5:
        small = small.filter(ImageFilter.GaussianBlur(float(rng.uniform(0.3, 0.9))))
    ink = np.asarray(small, dtype=np.float32) * rng.uniform(0.8, 1.5)
    if rng.random() < 0.5:
        rows, columns = ink.shape
        ink *= np.asarray(Image.fromarray(rng.uniform(0.55, 1.25, (4, 12)).astype(np.float32)).resize((columns, rows), Image.Resampling.BICUBIC))
    if rng.random() < 0.7:
        pitch, level = rng.uniform(26, 32), rng.uniform(10, 110)
        for axis in (0, 1):
            for position in np.arange(rng.uniform(0, pitch), ink.shape[axis], pitch).astype(int):
                line = level * (rng.random(ink.shape[1 - axis] // 6 + 1) < rng.uniform(0, 0.5)).repeat(6)[: ink.shape[1 - axis]]
                target = ink[position] if axis == 0 else ink[:, position]
                if rng.random() < 0.3:  # the ruling took a bit of the writing with it
                    target *= rng.uniform(0.3, 0.8)
                np.maximum(target, line, out=target)
    ink += rng.normal(0, 4, ink.shape)
    return np.clip(ink, 0, 255).astype(np.uint8)


def _written_line(rng: np.random.Generator, hand: _Hand, x: float, y: float) -> list[tuple[float, int, int]]:
    """Write the main line; returns the places that carry a label as ``(x, number, letter)``."""
    if rng.random() >= 0.62:
        if rng.random() < 0.06:
            hand.scribble(x, y)
        else:
            hand.write(plain_line(rng), x, y)
        return []
    mark = mark_text(rng)
    starts = hand.write(mark.text, x, y, rng.uniform(0.9, 1.35) if mark.heading else 1.0)
    places = [(x, mark.number, mark.letter)]
    if mark.letter_part > 0:
        places.append((starts[mark.letter_part], 0, mark.letter))
    if mark.number and rng.random() < (0.45 if mark.heading else 0.12):
        hand.underline(x, starts[-1], y)
    if rng.random() < 0.72:
        gap = rng.uniform(0.25, 3.0) if rng.random() < 0.6 else rng.uniform(0.15, 0.6)
        if rng.random() < 0.05:
            hand.scribble(starts[-1] + gap * _UNIT, y)
        else:
            hand.write(plain_line(rng), starts[-1] + gap * _UNIT, y)
    return places


def examples(rng: np.random.Generator, store: GlyphStore, writers: list[int], extra: int = 2) -> list[Example]:
    """One artificial line: its marks and up to ``extra`` places without a mark.

    Candidates close to a mark that do not hit its start (the number behind
    "Aufgabe") are left out: they are neither right nor wrong.
    """
    hand = _Hand(rng, store, writers[int(rng.integers(len(writers)))], writers)
    x, y = 1.4 * _UNIT, _BASELINE * _UNIT
    places = _written_line(rng, hand, x, y)
    if rng.random() < 0.06:
        hand.punch_mark(x - rng.uniform(0.8, 1.2) * _UNIT, y)
    for direction in (-1, 1):
        if rng.random() < 0.6:
            offset = direction * rng.uniform(1.1, 2.4) * _UNIT
            hand.write(filler(rng) if rng.random() < 0.7 else mark_text(rng).text, x + rng.uniform(-0.8, 3.0) * _UNIT, y + offset)
    digit = float(rng.uniform(20, 34))
    strength = _scanned(rng, hand.canvas, digit)
    mask = writing_mask(strength)
    size = digit * float(np.exp(rng.normal(-0.05, 0.17)))
    candidates = find_candidates(mask, find_components(mask), size)
    zoom = digit / _UNIT
    row = (_BASELINE - 0.45) * digit
    line = [c for c in candidates if abs(c.y - row) < 0.6 * digit]
    found: list[Example] = []
    for left, number, letter in places:
        near = [c for c in line if abs(c.x - left * zoom) < 0.45 * digit]
        if near:
            best = min(near, key=_distance(left * zoom, row))
            found.append(Example(cut_strip(strength, best), number, letter))
    end = max((left for left, _n, _l in places), default=-1.0) * zoom
    first = min((left for left, _n, _l in places), default=0.0) * zoom
    others = [c for c in line if c.x > end + 5 * digit or c.x < first - 0.5 * digit] if places else line
    behind = sorted(others, key=lambda c: (c.x > first, rng.random()))  # a punch mark left of the mark comes first
    for index in range(min(extra, len(behind))):
        if behind[index].x > first and rng.random() < 0.45:
            break
        found.append(Example(cut_strip(strength, behind[index]), 0, 0))
    return found


def _distance(x: float, y: float) -> Callable:
    """Sort key: distance of a candidate from a place."""
    return lambda candidate: abs(candidate.x - x) + abs(candidate.y - y)
