"""A whole invented page on squared paper: from the raster to the suggested frames."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from korrektor.core.domain.mark_suggestions import suggest_zuschnitt
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.mark_reader import read_page, readable
from korrektor.infrastructure.imaging.writing_ink import MARK_SCALE

TASKS = ["1A", "1B", "2A", "2B"]


def _page(lines: list[tuple[int, int, str]], width: int = 1240, height: int = 1000) -> np.ndarray:
    """Printed lines (left edge, middle, text) on squared paper, as the darkest channel at `MARK_SCALE`."""
    image = Image.new("L", (width, height), 245)
    draw = ImageDraw.Draw(image)
    step = round(5 / 25.4 * tuning.MARK_DPI)
    for x in range(12, width, step):
        draw.line((x, 0, x, height), fill=190)
    for y in range(9, height, step):
        draw.line((0, y, width, y), fill=190)
    for x, y, text in lines:
        draw.text((x, y), text, fill=40, font=ImageFont.load_default(34), anchor="lm", stroke_width=1)
    return np.asarray(image)


def test_marks_on_squared_paper_become_frames():
    darkest = _page([(110, 120, "1a) Der Graph steigt"), (190, 190, "weil f wächst"), (110, 330, "b) Der Graph ist flach"), (190, 400, "und bleibt es")])

    page = readable(read_page(darkest), 0)
    first, second = suggest_zuschnitt([page], TASKS)

    assert (first.text, second.text) == ("1A", "1B")
    assert first.box[1] * MARK_SCALE < 105 and 200 < first.box[3] * MARK_SCALE < 310
    assert second.box[1] * MARK_SCALE < 315 and second.box[3] * MARK_SCALE > 410
    assert page.width == pytest.approx(1240 / MARK_SCALE)


def test_punched_holes_and_dirt_do_not_stretch_a_frame():
    page = _page([(210, 120, "1a) Der Graph steigt"), (210, 190, "weil f wächst")])
    image = Image.fromarray(page)
    draw = ImageDraw.Draw(image)
    draw.arc((30, 160, 62, 192), 0, 360, fill=60, width=3)
    draw.line((40, 960, 46, 985), fill=60, width=4)
    for y in range(9, 1000, 30):  # stubs of the squares at the edge of the sheet
        draw.line((1212, y, 1234, y), fill=60, width=3)

    (region,) = suggest_zuschnitt([readable(read_page(np.asarray(image)), 0)], TASKS)

    assert region.box[0] * MARK_SCALE > 150
    assert region.box[3] * MARK_SCALE < 300


def test_an_empty_sheet_of_squared_paper_has_nothing_to_suggest():
    page = readable(read_page(_page([])), 0)

    assert suggest_zuschnitt([page], TASKS) == []
