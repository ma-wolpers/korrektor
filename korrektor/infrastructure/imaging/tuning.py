"""Tuning constants of the Scan-Werkstatt Auto-Justierung - the one place for every threshold.

All raster measures refer to the analysis raster (`ANALYSIS_DPI`); lengths
given in mm are converted where they are used. Calibrated on the synthetic
scans of `tests/scan_fixtures.py` and checked against real (anonymous)
sample pages outside the repository.
"""

# line-limit: data-only
from __future__ import annotations

ANALYSIS_DPI = 50
"""Resolution of the analysis rasters (A4 ≈ 413×585 px): fast, and with sub-pixel peaks ~0.1 mm precise."""

SIGNATURE_FACTOR = 2
"""Matching signatures are the analysis raster reduced by this factor (block mean) and blurred."""

INK_DELTA = 50
"""A pixel counts as ink if it is this much darker than the paper (90th percentile of the page)."""

MARGIN_FRACTION = 0.04
"""Border strip ignored for ink measures (scanner shadows, punched holes, staples)."""

BLANK_INK_FRACTION = 0.0015
"""Below this share of ink pixels in the inner page the page is empty (white back side)."""

SKEW_MAX_DEG = 10.0
SKEW_COARSE_STEP_DEG = 0.25
SKEW_FINE_STEP_DEG = 0.02
SKEW_MAX_POINTS = 60000
"""Deskew search range/steps and the point sample size of the projection profile."""

SKEW_CONTRAST = 8
"""Deskew points: pixels this many gray levels darker than their local paper (pale ruled lines: ~10-18, paper noise: ~2)."""

MATCH_MIN_SCORE = 0.35
"""Normalised correlation a page needs with a Grundseite to be assigned to it at all."""

MATCH_CONFIDENT_SCORE = 0.5
MATCH_CONFIDENT_MARGIN = 0.08
"""Below this score, or closer than this margin to the second best Grundseite, an assignment is "unsicher"."""

MATCH_SAME_PAGE_SCORE = 0.68
"""Without template: two scans this similar show the same page of the exam and may found a Grundseite.

Stricter than `MATCH_CONFIDENT_SCORE`, which only picks the best of *known*
Grundseiten. Synthetic scans (2026-12-25): same page 0.65-0.94 depending on
the amount of handwriting, different pages of one exam <= 0.64, written lined
paper <= 0.58, written squared paper <= 0.36.
"""

PRINT_CONTRAST = 25
PRINT_SCAN_CONTRAST = 12
"""Print check: a pixel counts as print of the template / as ink on the scan if it is this much darker than its paper."""

PRINT_BLOCKS = (8, 4)
PRINT_BLOCK_MIN_INK = 12
"""The page is checked in this many rows and columns of blocks; blocks with fewer ink pixels are skipped."""

PRINT_BLOCK_SHIFT = 4
PRINT_CHANCE_SHIFT = 10
"""A block may lie this many pixels (2 mm) off, for scanners that change the size; chance is averaged over the larger range."""

PRINT_MIN_PRESENCE = 0.6
"""Share of a template page's print, beyond chance, that must be on a scan to assign it.

Public handwriting datasets (2026-12-25, not in the repository): filled-in
pages 0.84-0.96, other handwritten letters <= 0.36; on synthetic exams with
real handwriting laid over them 95 % of the pages lie above 0.66.
"""

COMMON_PART_PAGES = 5
"""At most this many scans are laid on top of each other to get the print of a new Grundseite without the handwriting."""

MAX_SHIFT_FRACTION = 0.15
"""Largest shift searched when aligning, as a share of the page size (≈ 3 cm on A4)."""

ALIGN_CONTRAST_CAP = 80
"""Aligning a page (`registration.content_raster`): contrast above this many gray levels counts no more."""

COPY_MIN_PRESENCE = 0.9
COPY_MIN_BLOCKS = 3
COPY_NEAR_PX = 2
COPY_LETTER_PX = 4
"""Second copy of a sheet (`page_copies`): least share of each page found on the other, least blocks with content to say so, and
from which size on ink without a counterpart within 1 mm is something added (≈ 2 mm in both directions).

Synthetic pages, two scanners: same sheet 0.90-1.0 (68 of 72 above), other handwriting on the same page <= 0.90 and always
with ink of its own, other extra sheets <= 0.68.
"""

FIXED_PAGES_MEASURED = 5
"""Auto-Justierung "Nur neue Seiten": so many old pages of a Grundseite say where the new ones go (`scan_placement`)."""

INK_GUARD_MIN_PX = 4
INK_GUARD_BORDER = 0.12
"""Guard against cut-off writing (`ink_guard`): smaller specks (≈ 1 mm²) are dust; white border around the sheet while it is turned."""

PAPER_BLUR_RADIUS = 8
"""Radius (px, ≈ 4 mm) of the local paper level the content measures subtract (removes shadows/gradients)."""

BLANK_DETAIL_STD = 2.0
"""A white page also needs less structure than this (std of the local ink): faint grids stay above it."""

GRID_LINE_SPREAD_PX = 1
"""A full-length line may wander by this many pixels and still be removed before the writing test."""

GRID_WRITING_CONTRAST = 20
GRID_WRITING_FRACTION = 0.0015
"""A sheet is an unwritten grid if less than 0.15 % of it is darker than its paper by 20 levels once full-length lines are removed.

Real scans (2026-12-15): empty ruled sheets <= 0.05 %, one handwritten word ~0.3 %.
"""

WRITING_STROKE_PX = 3
WRITING_LINE_PX = 21
"""Writing direction: structure finer than a stroke or coarser than a line of writing (≈ 1 cm) is no line structure."""

WRITING_MIN_LINE_STRUCTURE = 2.0
"""The lines must stand out this much more across the page than down it: writing ~7, drawings ~1.5, sideways sheets < 0.2."""

WRITING_LINE_MIN_HEIGHT_PX = 3
WRITING_LINE_MIN_WIDTH_PX = 8
"""Smaller marks are no line of writing."""

WRITING_DRIFT_MIN_LINES = 5
WRITING_MAX_DRIFT = 0.12
"""From this many lines on a slanted margin is straightened, up to this slope (px sideways per px down)."""

WRITING_EVEN_MARGIN = 0.01
"""Raggedness (share of the width) below which two margins count as equally even."""

WRITING_CLEAR_SPACE = 0.1
"""Empty space, as a share of the height, from which on the start of the writing counts fully."""

WRITING_MIN_EVIDENCE = 0.4
"""Evidence needed to turn a page by its writing.

Public dataset of handwritten letters (2026-12-25, not in the repository):
79 of 80 upside-down pages found, 0 of 80 upright ones turned. Synthetic
sheets, harder on purpose: about 80 % found, at most 1 % wrongly turned.
"""

MIN_ROTATION_DEG = 0.05
MIN_SHIFT_MM = 0.3
MIN_SCALE_CHANGE = 0.002
"""Smaller corrections are dropped: the page then stays an untouched 1:1 copy instead of being rebuilt."""

PRINT_SCALE_MIN = 0.90
PRINT_SCALE_MAX = 1.03
PRINT_SCALE_STEP = 0.01
PRINT_SCALE_REFINE_STEPS = 8
"""Printer scales searched when a scan is laid onto the printed exam (`scan_pages.fit_scale`).

"An Seite anpassen" shrinks by 3-6 %, some copiers enlarge a little. Spike 2.8
(2026-12-30, synthetic exam, noise, handwriting strokes, up to 0.4° uncorrected
rotation): scale found to ±0.0025, regions off by at most 3.5 pt (shift only:
7-31 pt at 94-97 %), 0.35 s per page at `ANALYSIS_DPI`. The best coarse step is
refined in ``PRINT_SCALE_REFINE_STEPS`` between its neighbours, then by a parabola.
"""

PRINT_SCALE_TILES = (4, 3)
PRINT_SCALE_TILE_ROUNDS = 2
PRINT_SCALE_TILE_MIN_INK = 0.3
PRINT_SCALE_TILE_MAX_PX = 6.0
PRINT_SCALE_TILE_OUTLIER_PX = 1.0
PRINT_SCALE_MIN_TILES = 4
PRINT_SCALE_MIN_SPREAD = 0.4
"""Direct measurement after the search (`print_scale.residual_scale`): tile grid (rows, columns), rounds, least
windowed ink of a tile (mean, 0-255 scale) to trust its shift (footer text suffices, empty writing space does
not), largest believable tile shift and largest misfit of a tile before it is dropped (analysis pixels; the
search already put the scale within about 1 %, i.e. a few pixels at the corners), least tiles, least spread of
the tiles as a fraction of the page height.
"""

ON_PRINT_MAX_SKEW_DEG = 0.3
ON_PRINT_MAX_SHIFT_PT = 4.0
ON_PRINT_MAX_SCALE = 0.005
"""When an edited page lies on the printed exam (`template_alignment.lies_on_print`): straight, shifted at most
about 1.4 mm, at most 0.5 % too large or small (about 2 pt at the page edge). Regions are whole task areas,
so this is generous; a page outside it was not laid onto the print.
"""

MARK_DPI = 150
"""Resolution for reading task marks on own paper: a handwritten digit is about 25-45 px high."""

MARK_PAPER_PERCENTILE = 85
MARK_INK_CONTRAST = 25
MARK_MIN_USUAL_INK = 60
"""Paper level of the darkest colour channel, contrast from which a pixel is ink, least contrast taken for "usual ink"."""

LINE_SAMPLE_STEP_PX = 10
LINE_SHEET_EDGE_PX = 24
LINE_SAMPLE_RANK = 2
LINE_BESIDE_SHARE = 0.85
"""Ruling: of nine samples this far apart (±7 mm) all but this many must reach the level; beside a line this share of it is removed.

Close to the edge of the sheet the samples move inwards, so that lines ending there are removed as well.
"""

MARK_MASK_LEVEL = 90
"""Share (of 255) of the usual ink from which a pixel belongs to a character."""

MARK_SIZE_RANGE_PX = (14, 90)
MARK_SIZE_PERCENTILE = 65
"""Writing size of a page: this percentile of the heights of all connected areas within the range (2.4-15 mm)."""

MARK_MIN_HEIGHT = 0.4
MARK_FREE_LEFT = 0.7
MARK_FREE_LEFT_INK = 0.05
"""A mark may start at an area at least this high with free paper to its left (in writing sizes; ink allowed there in squared sizes)."""

MARK_TALL = 1.9
MARK_WINDOW = 1.5
"""Areas higher than this (in writing sizes) hold several lines together and are searched in windows of this height."""

STRIP_HEIGHT = 40
STRIP_WIDTH = 288
STRIP_CHARACTER_PX = 18
STRIP_LEAD = 0.6
"""Reading strip in pixels: one writing size becomes 18 px, the strip begins 0.6 sizes left of the candidate."""

STRIP_HAZE = 16
"""Strip values below this (of 255) are haze, not writing; changing it means training the model again."""

MARK_BEHIND_INK = 0.25
MARK_MARGIN_PERCENTILE = 10
"""Ink (in squared writing sizes) to the left from which a place stands behind other writing; left edge of the page's line starts."""

WRITING_MIN_SIZE = 0.2
"""Ink smaller than this in both directions (in writing sizes) is a speck and does not stretch a frame."""

WRITING_GROUP_CELL = 1.2
WRITING_GROUP_WIDTH = 2.0
"""Nor does ink that stands alone: grid cell in which neighbours are found and least added-up width of a group (writing sizes)."""

MARK_READING_WEIGHT = 0.95
MARK_READING_LIMIT = 10.0
MARK_HOPELESS_ODDS = -3.0
"""The model is surer than it should be on real pages: its log odds are scaled down and capped; readings below the last value are dropped."""

MARK_PLACE_ODDS = -1.4
MARK_FREE_INDENT = 3.3
MARK_INDENT_PRICE = 0.23
MARK_LOWEST_PLACE_ODDS = -5.6
MARK_BEHIND_ODDS = -2.25
"""Log odds of the place alone: at the left edge, from this indent on (writing sizes) falling to the lowest value, behind writing."""

# -- Ankreuzfelder (checkbox_detection, Schulpilot Stufe 2.12) -------------------------------

CHECKBOX_SCALE = 4.0
"""Pixels per point a check box is read at (288 dpi; finer than any scan, so nothing of the scan is lost)."""

CHECKBOX_DARK = 150
"""Gray value (of 255, darkest pen channel) below which a pixel is ink, on the scan and on the printed template."""

CHECKBOX_MARGIN_PT = 2.5
"""A cross reaches beyond its box: ink is looked for this far around the printed box."""

CHECKBOX_SEARCH_PT = 3.0
"""Each box looks for its printed border this far around where the layout has it (rest of the alignment, paper)."""

CHECKBOX_FOUND_MIN = 0.8
"""Share of the printed border that must lie on scan ink at the best place; less: the page does not lie on the print."""

CHECKBOX_PRINT_TOLERANCE_PT = 0.5
"""Ink this close to the found print is the print (border, neighbouring labels), not a cross."""

CHECKBOX_EMPTY_MAX = 0.04
CHECKBOX_CHECKED_MIN = 0.10
"""Extra ink as a share of the box area: at most empty, from this on ticked; in between is unclear."""

CHECKBOX_FILLED_MIN = 0.75
"""Share of the inside of the border that is ink, from which a box is filled in: in many classes that means
"corrected", so it is unclear, never ticked."""
