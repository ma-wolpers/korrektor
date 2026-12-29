"""mark_renderer caches: bounded, never stale, fast when repeated (load test)."""

from __future__ import annotations

import time

import pytest

from korrektor.core.domain.mark_geometry import LineExtent
from korrektor.core.domain.mark_symbols import MARK_SYMBOLS
from korrektor.infrastructure.rendering.mark_renderer import (
    EXPORT_PX_PER_PT,
    MarkStyle,
    clear_mark_caches,
    mark_cache_sizes,
    render_mark,
)

ZOOMS = [0.6 + 0.15 * step for step in range(10)]


def _styles() -> list[MarkStyle]:
    """300 comments (every sixth with a formula) and 200 symbol variants."""
    styles = [
        MarkStyle("text", f"Kommentar {n} $x_{{{n}}}^2$" if n % 6 == 0 else f"Kommentar Nummer {n}", "#1d4ed8", 14.0)
        for n in range(300)
    ]
    for n in range(200):
        symbol = MARK_SYMBOLS[n % len(MARK_SYMBOLS)]
        styles.append(MarkStyle("symbol", symbol.content, "#d62828", 12.0 + n % 7, 90.0 * (n % 4), bool(n % 2)))
    return styles


def test_same_values_same_bytes_changed_values_new_bytes():
    clear_mark_caches()
    base = MarkStyle("text", "Gut", "#d62828", 14.0)
    first = render_mark(base, 1.5).png
    assert render_mark(MarkStyle("text", "Gut", "#d62828", 14.0), 1.5).png == first
    variants = [
        MarkStyle("text", "Gut!", "#d62828", 14.0),
        MarkStyle("text", "Gut", "#1d4ed8", 14.0),
        MarkStyle("text", "Gut", "#d62828", 16.0),
        MarkStyle("text", "Gut", "#d62828", 14.0, 90.0),
        MarkStyle("text", "Gut", "#d62828", 14.0, 0.0, True),
    ]
    for variant in variants:
        assert render_mark(variant, 1.5).png != first, variant
    assert render_mark(base, 2.0).png != first  # zoom


def test_scaling_a_text_in_the_preview_sets_it_only_in_a_few_sizes():
    clear_mark_caches()
    for size in range(80, 960, 4):
        render_mark(MarkStyle("text", "Gut", "#d62828", size / 10), 1.5)
    assert mark_cache_sizes()[0] <= 3


def test_dragging_a_line_does_not_fill_the_memory():
    clear_mark_caches()
    for length in range(20, 400):
        render_mark(MarkStyle("symbol", "sym:wavy", "#d62828", 14.0, geometry=LineExtent(float(length))), 1.5)
    assert mark_cache_sizes()[0] == 0


@pytest.mark.parametrize("text", ["Gut gemacht", "aus $a=1$ folgt $b^2=2$", "zwei\nZeilen"])
@pytest.mark.parametrize("size", [8.0, 14.0, 37.0, 96.0])
@pytest.mark.parametrize("zoom", [0.7, 1.5, 3.0])
def test_a_text_is_as_large_in_the_preview_as_in_the_pdf(text, size, zoom):
    """Up to pixel rounding and the letter widths matplotlib rounds per font size (``GRENZE(vorschau-text)``)."""
    style = MarkStyle("text", text, "#d62828", size)
    preview, exported = render_mark(style, zoom), render_mark(style, EXPORT_PX_PER_PT)
    assert preview.width_px == pytest.approx(exported.width_pt * zoom, rel=0.015, abs=1.6)
    assert preview.height_px == pytest.approx(exported.height_pt * zoom, rel=0.015, abs=1.6)


def test_the_unturned_size_does_not_change_with_the_angle():
    upright = render_mark(MarkStyle("symbol", "sym:arrow_curved", "#d62828", 20.0), 2.0)
    turned = render_mark(MarkStyle("symbol", "sym:arrow_curved", "#d62828", 20.0, 37.0, True), 2.0)
    assert upright.unturned_px == (upright.width_px, upright.height_px) == turned.unturned_px
    assert turned.width_px > upright.width_px


def test_load_many_marks_and_repeated_zoom_stays_bounded_and_fast():
    clear_mark_caches()
    styles = _styles()
    visible = styles[:40]  # what one screen shows while zooming (40 × 10 zooms fit into stage 2)
    for style in styles:
        render_mark(style, 1.0)
    for _round in range(2):
        for zoom in ZOOMS:
            for style in visible:
                render_mark(style, zoom)
    stage1, stage2 = mark_cache_sizes()
    assert stage1 <= 256 and stage2 <= 512

    started = time.perf_counter()
    for zoom in ZOOMS:
        for style in visible:
            render_mark(style, zoom)
    assert time.perf_counter() - started < 2.0  # repeated zoom is served from the caches
