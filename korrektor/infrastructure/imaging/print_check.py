"""Is the print of a template page really on a scan? The proof behind every assignment to a Grundseite.

`registration.similarity` compares blurred pages and so answers "which
Grundseite does this page resemble most?". A sheet full of handwriting always
resembles some page of text a little, so with a template it could take the
place of a Grundseite it does not show (user report 2026-12-25). This module
answers the other question, pixel by pixel and in one direction only: how much
of the template's print lies on the scan where it belongs? Handwriting on top
does no harm - it is not asked about.

A densely written sheet covers any print to some degree. Only what the best
position covers *more* than an average position counts (`_above_chance`), so
1 means "all of the print is there", 0 "no better than chance". It is measured
in blocks that may each shift by a few pixels, because scanners change the size
of a page by about one percent.

Full-length lines are left out (`page_content.content_mask`): ruled paper is
the same everywhere and proves nothing. GRENZE: a template page with hardly any
print besides the header gives a weak proof; dense writing can pass it. Such
matches have a low similarity and are marked "unsicher".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import content_mask
from korrektor.infrastructure.imaging.page_raster import fit_to_shape
from korrektor.infrastructure.imaging.registration import fft_shape, max_shift
from korrektor.infrastructure.imaging.scan_pages import Reference, ScannedPage, oriented_raster


@dataclass(frozen=True)
class PrintPattern:
    """The print of one template page: its ink mask, the mask's spectrum, and the blocks that hold enough ink.

    ``shape`` is the size of the page raster, ``mask`` covers its inner page
    (`content_mask`). ``blocks`` are the top-left corners of the blocks,
    ``block_ink`` their masks. Without any block there is nothing to prove.
    """

    shape: tuple[int, int]
    mask: np.ndarray
    spectrum: np.ndarray
    blocks: list[tuple[int, int]]
    block_ink: np.ndarray


def _spectrum(mask: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """Real FFT of a mask (or a stack of masks), padded to ``shape``."""
    return np.fft.rfft2(mask.astype(np.float32), s=shape)


def print_pattern(reference: Reference) -> PrintPattern:
    """Prepare a template page once; every scan is then compared with it by `print_presence`."""
    mask = content_mask(reference.raster, tuning.PRINT_CONTRAST)
    rows, columns = tuning.PRINT_BLOCKS
    height, width = mask.shape[0] // rows, mask.shape[1] // columns
    corners = [(row * height, column * width) for row in range(rows) for column in range(columns)]
    corners = [(y, x) for y, x in corners if mask[y : y + height, x : x + width].sum() >= tuning.PRINT_BLOCK_MIN_INK]
    ink = np.array([mask[y : y + height, x : x + width] for y, x in corners], dtype=np.float32).reshape(-1, height, width)
    return PrintPattern(reference.raster.shape, mask, _spectrum(mask, fft_shape(mask.shape)), corners, ink)


def _thicken(mask: np.ndarray) -> np.ndarray:
    """The mask grown by one pixel in every direction, so half a pixel of misalignment does not count as missing print."""
    grown = mask.copy()
    grown[1:] |= mask[:-1]
    grown[:-1] |= mask[1:]
    result = grown.copy()
    result[:, 1:] |= grown[:, :-1]
    result[:, :-1] |= grown[:, 1:]
    return result


def _best_position(pattern: PrintPattern, scan: np.ndarray) -> tuple[int, int]:
    """Displacement ``(dy, dx)`` in pixels at which most of the template's print is covered by the scan."""
    size = fft_shape(pattern.mask.shape)
    covered = np.fft.fftshift(np.fft.irfft2(_spectrum(scan, size) * np.conj(pattern.spectrum), s=size))
    limit_x, limit_y = max_shift(pattern.mask.shape)
    top, left = size[0] // 2 - limit_y, size[1] // 2 - limit_x
    window = covered[top : top + 2 * limit_y + 1, left : left + 2 * limit_x + 1]
    row, column = np.unravel_index(int(np.argmax(window)), window.shape)
    return int(row) - limit_y, int(column) - limit_x


def scan_ink(view: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """What `print_presence` looks for print in: the ink of an oriented page raster, fitted to the template page's ``shape``."""
    return _thicken(content_mask(fit_to_shape(view, shape), tuning.PRINT_SCAN_CONTRAST))


def print_presence(pattern: PrintPattern, scan: np.ndarray) -> float:
    """Share of the template's print found in the ink of a scan (`scan_ink`), beyond chance (0..1).

    First the whole print is laid onto the scan, then every block looks for its
    own best place within `PRINT_BLOCK_SHIFT` pixels. What it covers there is
    compared with its average over all displacements up to `PRINT_CHANCE_SHIFT`.
    Blocks count by the root of their ink, so one dense paragraph does not
    outvote the rest. A template page without print cannot be disproved: 1.0.
    """
    if not pattern.blocks:
        return 1.0
    dy, dx = _best_position(pattern, scan)
    reach, (height, width) = tuning.PRINT_CHANCE_SHIFT, pattern.block_ink.shape[1:]
    limit_x, limit_y = max_shift(pattern.mask.shape)
    padded = np.pad(scan, ((limit_y + reach,) * 2, (limit_x + reach,) * 2))
    windows = np.stack(
        [
            padded[y + dy + limit_y :, x + dx + limit_x :][: height + 2 * reach, : width + 2 * reach]
            for y, x in pattern.blocks
        ]
    )
    size = windows.shape[1:]
    covered = np.fft.irfft2(_spectrum(windows, size) * np.conj(_spectrum(pattern.block_ink, size)), s=size)
    ink = pattern.block_ink.sum(axis=(1, 2))
    covered = covered[:, : 2 * reach + 1, : 2 * reach + 1] / ink[:, None, None]
    near = slice(reach - tuning.PRINT_BLOCK_SHIFT, reach + tuning.PRINT_BLOCK_SHIFT + 1)
    weights = np.sqrt(ink)
    return float((_above_chance(covered[:, near, near].max(axis=(1, 2)), covered.mean(axis=(1, 2))) * weights).sum() / weights.sum())


def _above_chance(best: np.ndarray, average: np.ndarray) -> np.ndarray:
    """How far ``best`` lies between the average cover and full cover (0..1); a fully black block proves nothing."""
    return np.clip((best - average) / np.maximum(1.0 - average, 0.02), 0.0, 1.0)


def confirm_print(scanned: ScannedPage, patterns: Sequence[PrintPattern]) -> None:
    """Check the Grundseiten the page resembles for their print; sets ``scanned.printed`` and the final quarter turn.

    Runs after `scan_pages.match_page`. Checked are all Grundseiten above
    `MATCH_MIN_SCORE`, under both turns. The turn under which the best confirmed
    Grundseite lies is taken: print that is really there also says which way
    is up. Without any confirmed print the page fits no Grundseite and keeps
    the turn `match_page` chose.
    """
    inks: dict[tuple[float, tuple[int, int]], np.ndarray] = {}

    def is_printed(quarter: float, pattern: PrintPattern) -> bool:
        key = (quarter, pattern.shape)
        if key not in inks:
            inks[key] = scan_ink(oriented_raster(scanned, quarter), pattern.shape)
        return print_presence(pattern, inks[key]) >= tuning.PRINT_MIN_PRESENCE

    confirmed = {
        quarter: tuple(score >= tuning.MATCH_MIN_SCORE and is_printed(quarter, pattern) for pattern, score in zip(patterns, scores))
        for quarter, scores in scanned.quarter_scores.items()
    }

    def best_confirmed(quarter: float) -> float:
        return max((score for score, there in zip(scanned.quarter_scores[quarter], confirmed[quarter]) if there), default=-1.0)

    if any(map(any, confirmed.values())):
        scanned.quarter = max(confirmed, key=best_confirmed)
        scanned.scores = tuple(scanned.quarter_scores[scanned.quarter])
    scanned.printed = confirmed[scanned.quarter]
