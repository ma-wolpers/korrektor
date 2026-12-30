"""Comparing pages: which Grundseite a scan shows (similarity) and how far it is shifted (alignment).

Both work on "ink images" (255 - gray, so paper is 0 and ink is positive)
of equal shape (`page_raster.fit_to_shape`, top-left anchored like the
Zuschnitt boxes):

- `signature` + `similarity`: reduced, blurred, zero-mean, unit-norm images
  (kept as spectra); the circular cross-correlation peak is then the normalised correlation at
  the best shift (≈ -1..1). Blurring turns text lines into blocks, so the
  layout decides, not the letters - handwriting lowers the score a little
  but rarely changes the winner.
- `align_shift`: phase correlation on the full analysis rasters with a Hann
  window, peak refined by a parabola per axis (sub-pixel). `align` also
  returns the peak height: how well the two fit at that shift, which lets a
  caller compare candidate scales (`scan_pages.fit_scale`).

Shifts are returned as the displacement of the *moving* content relative to
the reference, in pixels, right/down positive; the correcting
`PageEdit` offset is the negative displacement.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_raster import box_blur


def _reduce(raster: np.ndarray, factor: int) -> np.ndarray:
    """Block mean by ``factor`` (edge rows/columns that do not fill a block are dropped)."""
    height, width = (raster.shape[0] // factor) * factor, (raster.shape[1] // factor) * factor
    blocks = raster[:height, :width].astype(np.float32).reshape(height // factor, factor, width // factor, factor)
    return blocks.mean(axis=(1, 3))


def _fast_length(length: int) -> int:
    """Smallest number >= ``length`` whose only prime factors are 2, 3 and 5 - an FFT of that size is about 2.5 times faster."""
    while True:
        rest = length
        for factor in (2, 3, 5):
            while rest % factor == 0:
                rest //= factor
        if rest == 1:
            return length
        length += 1


def fft_shape(shape: tuple[int, int]) -> tuple[int, int]:
    """Size the signature spectra are computed at (the zero-mean image is padded with zeros)."""
    return _fast_length(shape[0]), _fast_length(shape[1])


@dataclass(frozen=True)
class Signature:
    """Matching signature of a page: shape and spectrum (real FFT) of its reduced, blurred, unit-norm ink image.

    The spectrum is computed once per page view and Grundseite, so a
    comparison costs one inverse FFT instead of three FFTs. ``shape`` is the
    image's own size, the spectrum has the slightly larger `fft_shape`.
    """

    shape: tuple[int, int]
    spectrum: np.ndarray


def signature(raster: np.ndarray) -> Signature:
    """Signature of an analysis raster: reduced, inverted, blurred, zero mean, unit norm - kept as its spectrum."""
    ink = 255.0 - _reduce(raster, tuning.SIGNATURE_FACTOR)
    blurred = box_blur(box_blur(ink, 1), 1)
    centred = blurred - blurred.mean()
    norm = float(np.linalg.norm(centred))
    unit = centred / norm if norm > 0 else centred
    return Signature(unit.shape, np.fft.rfft2(unit, s=fft_shape(unit.shape)))


def _peak(surface: np.ndarray, max_shift: tuple[int, int]) -> tuple[float, float, float]:
    """Sub-pixel peak ``(dx, dy, value)`` of a circular correlation surface within ±``max_shift`` (x, y)."""
    centred = np.fft.fftshift(surface)
    height, width = centred.shape
    center_y, center_x = height // 2, width // 2
    limit_x, limit_y = min(max_shift[0], center_x - 1), min(max_shift[1], center_y - 1)
    window = centred[center_y - limit_y : center_y + limit_y + 1, center_x - limit_x : center_x + limit_x + 1]
    row, column = np.unravel_index(int(np.argmax(window)), window.shape)
    value = float(window[row, column])

    def refine(values: np.ndarray, index: int) -> float:
        if 0 < index < values.size - 1:
            left, middle, right = values[index - 1], values[index], values[index + 1]
            curvature = left - 2 * middle + right
            if curvature < 0:
                return 0.5 * (left - right) / curvature
        return 0.0

    dy = row - limit_y + refine(window[:, column], row)
    dx = column - limit_x + refine(window[row, :], column)
    return float(dx), float(dy), value


def max_shift(shape: tuple[int, int]) -> tuple[int, int]:
    """Largest searched displacement (x, y) in pixels for images of ``shape``."""
    return int(shape[1] * tuning.MAX_SHIFT_FRACTION), int(shape[0] * tuning.MAX_SHIFT_FRACTION)


def similarity(reference: Signature, moving: Signature) -> float:
    """Normalised correlation of two signatures of equal shape at their best shift (≈ -1..1, 1 = identical)."""
    if reference.shape != moving.shape:
        raise ValueError("similarity: Signaturen unterschiedlicher Größe")
    surface = np.fft.irfft2(moving.spectrum * np.conj(reference.spectrum), s=fft_shape(reference.shape))
    return _peak(surface, max_shift(reference.shape))[2]


def align_shift(reference: np.ndarray, moving: np.ndarray) -> tuple[float, float]:
    """Displacement ``(dx, dy)`` in pixels of ``moving``'s content relative to ``reference`` (rasters of equal shape)."""
    dx, dy, _ = align(reference, moving)
    return dx, dy


def align(reference: np.ndarray, moving: np.ndarray) -> tuple[float, float, float]:
    """`align_shift` plus the height of the phase-correlation peak (higher = the contents fit better at that shift)."""
    if reference.shape != moving.shape:
        raise ValueError("align_shift: Raster unterschiedlicher Größe")
    window = np.outer(np.hanning(reference.shape[0]), np.hanning(reference.shape[1])).astype(np.float32)
    reference_ink = (255.0 - reference.astype(np.float32)) * window
    moving_ink = (255.0 - moving.astype(np.float32)) * window
    cross = np.fft.rfft2(moving_ink) * np.conj(np.fft.rfft2(reference_ink))
    surface = np.fft.irfft2(cross / (np.abs(cross) + 1e-6), s=reference.shape)
    return _peak(surface, max_shift(reference.shape))
