"""Scan-Werkstatt raster basis: one affine formula for marks, preview raster and overlay; dark-wins composite."""

from pathlib import Path

import fitz
import numpy as np
import pytest
from PIL import Image, ImageDraw

from korrektor.core.domain.page_geometry import PageTransform
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import is_blank, is_empty_grid
from korrektor.infrastructure.imaging.page_raster import dark_wins, fit_to_shape, pixmap_to_array, rasterize_page, transform_raster
from korrektor.infrastructure.imaging.registration import align_shift, signature, similarity
from korrektor.infrastructure.imaging.skew import estimate_skew
from korrektor.infrastructure.pdf.page_editing import PageEdit, render_edited_page, source_transform
from tests.scan_fixtures import blank_image, grid_image, image_pdf, render_gray, scan_image, scribble, template_pdf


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


@pytest.mark.parametrize("edit", [PageEdit(rotation_deg=3.0), PageEdit(rotation_deg=-2.0, offset_x_pt=20.0, offset_y_pt=-15.0), PageEdit(rotation_deg=180.0), PageEdit(rotation_deg=90.0, offset_x_pt=10.0), PageEdit(rotation_deg=1.5, offset_x_pt=-6.0, scale=1.04), PageEdit(scale=0.97)])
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


@pytest.mark.parametrize("source_scale", [0.6, 0.8, 1.5, 2.0])
def test_transform_raster_draws_a_cached_raster_at_another_scale(source_scale: float):
    """Overlay: rasters cached at one resolution, drawn at the canvas scale; a square lands where `map_point` says.

    A synthetic square instead of a rendered PDF: MuPDF draws thin lines
    with a minimum pixel width, so ink weights differ between resolutions.
    """
    width, height, target_scale = 200.0, 300.0, 0.6
    raster = np.full((round(height * source_scale), round(width * source_scale)), 255, dtype=np.uint8)
    x0, y0, side = 60.0, 90.0, 20.0
    raster[round(y0 * source_scale) : round((y0 + side) * source_scale), round(x0 * source_scale) : round((x0 + side) * source_scale)] = 0
    transform = PageTransform(width, height, 7.0, 15.0, -10.0)
    moved = transform_raster(raster, transform, source_scale, target_scale=target_scale)
    expected_x, expected_y = transform.map_point(x0 + side / 2, y0 + side / 2)
    centre_x, centre_y = _ink_centroid(moved)
    assert moved.shape == (round(height * target_scale), round(width * target_scale))
    assert abs((centre_x + 0.5) - expected_x * target_scale) < 0.3 and abs((centre_y + 0.5) - expected_y * target_scale) < 0.3


def test_the_analysis_does_not_see_annotations(tmp_path: Path):
    """Korrektor's marks are annotations: a corrected page is compared by its print and writing, like the written page."""
    with fitz.open(template_pdf(tmp_path / "t.pdf", pages=1)) as document:
        plain = rasterize_page(document, 1, 0.8)
        document[0].add_freetext_annot(fitz.Rect(100, 300, 400, 500), "Zeichen", fontsize=60)
        assert np.array_equal(rasterize_page(document, 1, 0.8), plain)


def test_dark_wins_takes_the_darkest_pixel_and_rejects_mixed_sizes():
    first = np.array([[255, 10], [100, 200]], dtype=np.uint8)
    second = np.array([[0, 50], [150, 199]], dtype=np.uint8)
    assert dark_wins([first, second]).tolist() == [[0, 10], [100, 199]]
    with pytest.raises(ValueError):
        dark_wins([first, np.zeros((3, 3), dtype=np.uint8)])


def test_fit_to_shape_pads_white_and_crops_top_left():
    raster = np.zeros((2, 3), dtype=np.uint8)
    assert fit_to_shape(raster, (3, 2)).tolist() == [[0, 0], [0, 0], [255, 255]]


# --- analysis: deskew, matching, alignment, content -----------------------------------

_SCALE = tuning.ANALYSIS_DPI / 72.0
_MM = 25.4 / 72.0


def _analysis_rasters(tmp_path: Path, images: list) -> list[np.ndarray]:
    document = fitz.open(image_pdf(tmp_path / "scan.pdf", images))
    try:
        return [rasterize_page(document, number, _SCALE) for number in range(1, document.page_count + 1)]
    finally:
        document.close()


def _straightened(raster: np.ndarray, degrees: float) -> np.ndarray:
    height, width = raster.shape
    return transform_raster(raster, PageTransform(width / _SCALE, height / _SCALE, degrees), _SCALE)


@pytest.mark.parametrize("tilt", [0.0, 1.3, -2.7, 3.9])
def test_deskew_finds_the_tilt_of_a_written_exam_page(tmp_path: Path, tilt: float):
    template = fitz.open(template_pdf(tmp_path / "t.pdf", pages=3))
    image = scan_image(scribble(render_gray(template, 2), seed=1), tilt_deg=tilt)
    template.close()
    assert estimate_skew(_analysis_rasters(tmp_path, [image])[0]) == pytest.approx(tilt, abs=0.1)


def test_deskew_straightens_squared_paper(tmp_path: Path):
    assert estimate_skew(_analysis_rasters(tmp_path, [grid_image(written=True, tilt_deg=-1.5)])[0]) == pytest.approx(-1.5, abs=0.1)


@pytest.mark.parametrize("tilt", [2.0, -1.2])
def test_deskew_straightens_a_pale_ruled_sheet(tmp_path: Path, tilt: float):
    """Pale lines stay above the global ink threshold; the deskew points use the local paper level (real scan, 2026-12-15)."""
    image = _ruled(False, faint=True).rotate(tilt, resample=Image.Resampling.BILINEAR, fillcolor=248)
    assert estimate_skew(_analysis_rasters(tmp_path, [image])[0]) == pytest.approx(tilt, abs=0.1)


def test_matching_names_the_right_grundseite_and_the_upside_down_scan(tmp_path: Path):
    """Pages share header and footer; the body decides. Upside down only matches after the 180° turn."""
    template = fitz.open(template_pdf(tmp_path / "t.pdf", pages=4))
    references = [signature(rasterize_page(template, number, _SCALE)) for number in range(1, 5)]
    image = scan_image(scribble(render_gray(template, 3), seed=2), tilt_deg=0.8, shift_mm=(3, -2), upside_down=True)
    template.close()
    raster = _analysis_rasters(tmp_path, [image])[0]
    skew = estimate_skew(raster)
    upright = [similarity(reference, signature(fit_to_shape(_straightened(raster, skew + 180.0), raster.shape))) for reference in references]
    as_is = [similarity(reference, signature(fit_to_shape(_straightened(raster, skew), raster.shape))) for reference in references]
    assert int(np.argmax(upright)) == 2 and max(upright) > tuning.MATCH_CONFIDENT_SCORE
    assert max(upright) - sorted(upright)[-2] > tuning.MATCH_CONFIDENT_MARGIN
    assert max(upright) > max(as_is)


def test_alignment_measures_the_shift_to_a_tenth_of_a_millimetre(tmp_path: Path):
    template = fitz.open(template_pdf(tmp_path / "t.pdf", pages=2))
    reference = rasterize_page(template, 2, _SCALE)
    image = scan_image(scribble(render_gray(template, 2), seed=3), shift_mm=(4.0, -3.0))
    template.close()
    dx, dy = align_shift(reference, fit_to_shape(_analysis_rasters(tmp_path, [image])[0], reference.shape))
    assert dx / _SCALE * _MM == pytest.approx(4.0, abs=0.25) and dy / _SCALE * _MM == pytest.approx(-3.0, abs=0.25)


def _ruled(written: bool, faint: bool = False, margin_line: bool = False) -> Image.Image:
    image = Image.new("L", (827, 1170), 248)
    draw = ImageDraw.Draw(image)
    for y in range(120, 1110, 33):
        draw.line((60, y, 767, y), fill=215 if faint else 150, width=1)
    if margin_line:
        draw.line((140, 60, 140, 1110), fill=150, width=2)
    return scribble(image, seed=2) if written else image


def test_white_pages_are_blank_but_faint_grids_are_not(tmp_path: Path):
    """A faint ruled sheet has no ink pixels, yet it must never be deleted as white."""
    blank, faint_ruled, ruled = _analysis_rasters(tmp_path, [blank_image(), _ruled(False, faint=True), _ruled(False)])
    assert is_blank(blank)
    assert not is_blank(faint_ruled) and not is_blank(ruled)


def test_only_unwritten_grids_count_as_empty(tmp_path: Path):
    template = fitz.open(template_pdf(tmp_path / "t.pdf", pages=1))
    exam_page = render_gray(template, 1)
    template.close()
    pages = [grid_image(written=False), grid_image(written=True), _ruled(False), _ruled(True), _ruled(False, margin_line=True), _ruled(False, faint=True), exam_page, blank_image()]
    rasters = _analysis_rasters(tmp_path, pages)
    assert [is_empty_grid(raster) for raster in rasters] == [True, False, True, False, True, True, False, False]
