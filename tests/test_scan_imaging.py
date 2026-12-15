"""Scan-Werkstatt raster basis: one affine formula for marks, preview raster and overlay; dark-wins composite."""

from pathlib import Path

import fitz
import numpy as np
import pytest

from app.core.domain.page_geometry import PageTransform
from app.infrastructure.imaging.page_raster import dark_wins, fit_to_shape, pixmap_to_array, rasterize_page, transform_raster
from app.infrastructure.pdf.page_editing import PageEdit, render_edited_page, source_transform
from tests.scan_fixtures import template_pdf


def _ink_centroid(raster: np.ndarray) -> tuple[float, float]:
    """Ink-weighted centroid (a hard threshold would drop thin, anti-aliased lines depending on their sub-pixel phase)."""
    weight = 255.0 - raster.astype(float)
    ys, xs = np.indices(raster.shape)
    return float((weight * xs).sum() / weight.sum()), float((weight * ys).sum() / weight.sum())


def test_affine_is_the_map_point_formula():
    transform = PageTransform(100.0, 200.0, 33.0, 4.0, -7.0)
    a, b, c, d, e, f = transform.affine()
    for x, y in ((0.0, 0.0), (100.0, 0.0), (37.5, 150.0)):
        assert transform.map_point(x, y) == pytest.approx((a * x + b * y + c, d * x + e * y + f))
    assert PageTransform(100.0, 200.0, 90.0).map_point(50.0, 0.0) == pytest.approx((200.0, 50.0))


@pytest.mark.parametrize("edit", [PageEdit(rotation_deg=3.0), PageEdit(rotation_deg=-2.0, offset_x_pt=20.0, offset_y_pt=-15.0), PageEdit(rotation_deg=180.0), PageEdit(rotation_deg=90.0, offset_x_pt=10.0)])
def test_transform_raster_matches_the_written_page(tmp_path: Path, edit: PageEdit):
    """The overlay raster puts the content where `render_edited_page` (= the written PDF) puts it."""
    source = fitz.open(template_pdf(tmp_path / "t.pdf", pages=2))
    try:
        scale = 0.8
        moved = transform_raster(rasterize_page(source, 2, scale), source_transform(source, 2, edit), scale)
        exact = pixmap_to_array(fitz.Pixmap(fitz.csGRAY, render_edited_page(source, 2, edit, scale)))
    finally:
        source.close()
    assert abs(moved.shape[0] - exact.shape[0]) <= 1 and abs(moved.shape[1] - exact.shape[1]) <= 1
    moved = fit_to_shape(moved, exact.shape)
    moved_x, moved_y = _ink_centroid(moved)
    exact_x, exact_y = _ink_centroid(exact)
    assert abs(moved_x - exact_x) < 0.75 and abs(moved_y - exact_y) < 0.75  # < 0.3 mm at this scale


def test_dark_wins_takes_the_darkest_pixel_and_rejects_mixed_sizes():
    first = np.array([[255, 10], [100, 200]], dtype=np.uint8)
    second = np.array([[0, 50], [150, 199]], dtype=np.uint8)
    assert dark_wins([first, second]).tolist() == [[0, 10], [100, 199]]
    with pytest.raises(ValueError):
        dark_wins([first, np.zeros((3, 3), dtype=np.uint8)])


def test_fit_to_shape_pads_white_and_crops_top_left():
    raster = np.zeros((2, 3), dtype=np.uint8)
    assert fit_to_shape(raster, (3, 2)).tolist() == [[0, 0], [0, 0], [255, 255]]
