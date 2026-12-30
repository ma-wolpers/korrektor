"""Extent of a mark: which mark has which, JSON form, copies, schema v5 -> v6, and that lines grow without getting thicker."""

from __future__ import annotations

import math
from dataclasses import fields

import pytest

from korrektor.core.domain.mark_factory import clone_mark, new_mark
from korrektor.core.domain.mark_geometry import EM_PER_FONT_SIZE, BoxExtent, InkPath, LineExtent, ink_path_around
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import MARK_SYMBOLS, SYMBOL_BY_KEY, Resize
from korrektor.core.domain.model_students import LiveValue
from korrektor.core.domain.models import PdfAnnotation
from korrektor.core.domain.schema_migration import migrate_schema, migrate_v5_marks
from korrektor.infrastructure.rendering.mark_renderer import EXPORT_PX_PER_PT, MarkStyle, render_mark_image


def _mark(content="✓", kind=MarkKind.SYMBOL, **values) -> PdfAnnotation:
    return PdfAnnotation("a", "p.pdf", 1, kind.value, content, "#d62828", 100.0, 100.0, **{"font_size": 20.0, **values})


@pytest.mark.parametrize("symbol", MARK_SYMBOLS, ids=lambda s: s.key)
def test_every_symbol_has_the_geometry_its_catalog_entry_says(symbol):
    form = {Resize.SCALE: type(None), Resize.LENGTH: LineExtent, Resize.BOX: BoxExtent}[symbol.resize]
    assert isinstance(_mark(symbol.content).geometry, form)
    assert isinstance(_mark(symbol.content, geometry=InkPath(((0.0, 0.0),))).geometry, form)  # a foreign form never stays


def test_a_line_without_a_length_gets_the_standard_one_and_keeps_its_own():
    assert _mark("sym:wavy").geometry.length_pt == pytest.approx(2.4 * 20.0 * EM_PER_FONT_SIZE)
    assert _mark("sym:wavy", geometry=LineExtent(300.0)).geometry == LineExtent(300.0)


def test_texts_and_unknown_symbols_have_no_geometry_and_ink_always_has_one():
    assert _mark("Gut", MarkKind.TEXT, geometry=LineExtent(3.0)).geometry is None
    assert _mark("△").geometry is None
    assert _mark("", MarkKind.INK).geometry == InkPath(())


@pytest.mark.parametrize(
    "mark",
    [
        _mark("sym:strike", geometry=LineExtent(123.25)),
        _mark("", MarkKind.INK, geometry=InkPath(((-1.0, 2.5), (1.0, -2.5)))),
        _mark("Gut", MarkKind.TEXT, text_paper=True),
    ],
)
def test_the_json_form_brings_the_mark_back(mark):
    assert PdfAnnotation.from_dict(mark.to_dict()) == mark


def test_unreadable_geometry_becomes_the_standard_one():
    for broken in ({"length_pt": "lang"}, {"width_pt": 3}, [1], {"points_pt": "1,2 3"}, {"points_pt": [[1, 2]]}):
        assert PdfAnnotation.from_dict({**_mark("sym:strike").to_dict(), "geometry": broken}).geometry == _mark("sym:strike").geometry


def test_an_unreadable_stroke_is_empty_and_keeps_the_exam_readable():
    damaged = {**_mark("", MarkKind.INK).to_dict(), "geometry": {"points_pt": "1,2 x"}}
    assert PdfAnnotation.from_dict(damaged).geometry == InkPath(())


def test_marks_without_extent_are_written_as_before():
    """The fingerprint hashes the JSON form: a new key would have every PDF rewritten."""
    assert not {"geometry", "text_paper", "text_font"} & set(_mark().to_dict())


def test_a_copy_keeps_every_field_but_id_and_group():
    base = _mark(
        "7", MarkKind.TEXT, task_code="1A", region_id="r", rotation_deg=37.5, sync_group_id="sg", position_detached=True,
        mirrored=True, live_value=LiveValue("points"), page_level=True, text_paper=True, text_font="georgia",
    )
    copy = clone_mark(base, student_pdf="q.pdf")
    changed = {field.name for field in fields(PdfAnnotation) if getattr(copy, field.name) != getattr(base, field.name)}
    assert changed == {"annotation_id", "student_pdf", "sync_group_id", "position_detached"}
    assert copy.annotation_id.startswith("ann-") and clone_mark(base).annotation_id != copy.annotation_id


def test_a_new_symbol_gets_its_standard_angle():
    place = {"page_number": 1, "color_hex": "#d62828", "x": 1.0, "y": 2.0}
    assert new_mark(MarkKind.SYMBOL, "sym:strike", **place).rotation_deg == 20.56
    assert new_mark(MarkKind.SYMBOL, "sym:strike", rotation_deg=0.0, **place).rotation_deg == 0.0
    assert new_mark(MarkKind.TEXT, "sym:strike", **place).rotation_deg == 0.0


def test_the_anchor_of_a_stroke_is_the_middle_of_its_box():
    assert ink_path_around([(10, 10), (30, 20), (20, 40)]) == ((20.0, 25.0), InkPath(((-10.0, -15.0), (10.0, -5.0), (0.0, 15.0))))


def _v5(content: str, **values):
    mark = {"annotation_id": "a", "annotation_type": "symbol", "content": content, "font_size": 20.0, "rotation_deg": 0.0, **values}
    return {"schema_version": 5, "pdf_annotations": [mark]}


@pytest.mark.parametrize(
    ("rotation", "mirrored", "angle"), [(0.0, False, 20.56), (0.0, True, 339.44), (90.0, False, 110.56), (345.0, False, 5.56), (15.0, True, 354.44)]
)
def test_v5_strike_through_becomes_a_turned_line(rotation, mirrored, angle):
    raw = migrate_schema(_v5("sym:strike", rotation_deg=rotation, mirrored=mirrored))
    mark = raw["pdf_annotations"][0]
    assert raw["schema_version"] == 8
    assert (mark["rotation_deg"], mark["mirrored"]) == (angle, False)
    assert mark["geometry"]["length_pt"] == pytest.approx(math.hypot(2, 0.75) * 20 * 96 / 72, rel=1e-3)


def test_v5_strike_through_covers_the_same_box_afterwards():
    """488 x 220 px was the slanted shape of v5 at 20 pt in export resolution."""
    raw = migrate_schema(_v5("sym:strike"))["pdf_annotations"][0]
    image = render_mark_image(MarkStyle.of(PdfAnnotation.from_dict(raw)), EXPORT_PX_PER_PT)
    ink = image.getchannel("A").getbbox()
    pad = round(0.08 * 20 * EM_PER_FONT_SIZE * EXPORT_PX_PER_PT)
    assert ink[2] - ink[0] == pytest.approx(488 - 2 * pad, abs=8) and ink[3] - ink[1] == pytest.approx(220 - 2 * pad, abs=8)
    left = image.crop((0, 0, image.width // 4, image.height)).getchannel("A").getbbox()
    assert left[1] > image.height / 2  # it still rises


def test_v5_lines_get_their_present_length_and_odd_angles_the_step_they_were_shown_on():
    wavy = migrate_v5_marks(_v5("sym:wavy", rotation_deg=10.0, mirrored=True))["pdf_annotations"][0]
    assert (wavy["rotation_deg"], wavy["mirrored"]) == (15.0, True)
    assert wavy["geometry"]["length_pt"] == pytest.approx(_mark("sym:wavy").geometry.length_pt)
    check = migrate_v5_marks(_v5("✓", rotation_deg=52.0))["pdf_annotations"][0]
    assert check["rotation_deg"] == 45.0 and "geometry" not in check


def test_only_v5_is_migrated_and_only_once():
    raw = migrate_schema(_v5("sym:strike"))
    assert migrate_schema({**raw, "pdf_annotations": [dict(raw["pdf_annotations"][0])]}) == raw
    text = _v5("sym:strike", annotation_type="text")
    assert "geometry" not in migrate_v5_marks(text)["pdf_annotations"][0]


@pytest.mark.parametrize("key", [symbol.key for symbol in MARK_SYMBOLS if symbol.resize is Resize.LENGTH])
def test_a_longer_line_is_not_thicker_and_a_thicker_one_not_longer(key):
    def ink(font_size, length):
        style = MarkStyle("symbol", SYMBOL_BY_KEY[key].content, "#d62828", font_size, geometry=LineExtent(length))
        box = render_mark_image(style, EXPORT_PX_PER_PT).getchannel("A").getbbox()
        return (box[2] - box[0]) / EXPORT_PX_PER_PT, (box[3] - box[1]) / EXPORT_PX_PER_PT

    short, long, thick = ink(20.0, 60.0), ink(20.0, 240.0), ink(40.0, 240.0)
    assert long[0] - short[0] == pytest.approx(180.0, abs=1.0)
    assert long[1] == pytest.approx(short[1], abs=0.4)
    assert thick[0] == pytest.approx(long[0], abs=4.0) and thick[1] > 1.5 * long[1]
