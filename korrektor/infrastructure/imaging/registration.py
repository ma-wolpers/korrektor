"""Comparing pages: which Grundseite a scan shows (similarity) and how far it is shifted (alignment).

Both work on "ink images" (255 - gray, so paper is 0 and ink is positive)
of equal shape (`page_raster.fit_to_shape`, top-left anchored like the
Zuschnitt boxes):

- `signature` + `similarity`: reduced, blurred, zero-mean, unit-norm images
  (kept as spectra); the circular cross-correlation peak is then the normalised correlation at
  the best shift (≈ -1..1). Blurring turns text lines into blocks, so the
  layout decides, not the letters - handwriting lowers the score a little
  but rarely changes the winner.
- `Aligner` (`align_shift` for one comparison): the shift at which most of the
  reference's content lies on ink of the scan, sub-pixel, and how much of it
  does there, which lets a caller compare candidate scales
  (`print_scale.fit_scale`). It weighs by ink, so handwriting beside the print
  does no harm. Phase correlation gives every spatial frequency the same say
  instead: with little print under much handwriting its peak was a chance hit up
  to 4.5 cm away, which pushed writing off the page (synthetic pages,
  2026-12-31: 55 of 80; now 0, at most 0.6 mm off).
- `phase_shift`: phase correlation, only for small parts that already lie on each
  other and show mostly the same print (`print_scale.residual_scale`).

Shifts are returned as the displacement of the *moving* content relative to
the reference, in pixels, right/down positive; the correcting
`PageEdit` offset is the negative displacement.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import content_contrast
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


def correlation_peak(reference: np.ndarray, moving: np.ndarray, shape: tuple[int, int]) -> tuple[float, float, float]:
    """Best shift ``(dx, dy, value)`` within `max_shift` between two images of ``shape``, given as spectra of size `fft_shape`.

    The one search behind `similarity`, `Aligner` and the print check (`print_check.print_presence`).
    """
    return _peak(np.fft.irfft2(moving * np.conj(reference), s=fft_shape(shape)), max_shift(shape))


def similarity(reference: Signature, moving: Signature) -> float:
    """Normalised correlation of two signatures of equal shape at their best shift (≈ -1..1, 1 = identical)."""
    if reference.shape != moving.shape:
        raise ValueError("similarity: Signaturen unterschiedlicher Größe")
    return correlation_peak(reference.spectrum, moving.spectrum, reference.shape)[2]


def phase_shift(reference: np.ndarray, moving: np.ndarray) -> tuple[float, float]:
    """Displacement ``(dx, dy)`` of ``moving`` by phase correlation: very precise, if both show mostly the same content (module docstring)."""
    if reference.shape != moving.shape:
        raise ValueError("phase_shift: Raster unterschiedlicher Größe")
    window = np.outer(np.hanning(reference.shape[0]), np.hanning(reference.shape[1])).astype(np.float32)
    reference_ink = (255.0 - reference.astype(np.float32)) * window
    moving_ink = (255.0 - moving.astype(np.float32)) * window
    cross = np.fft.rfft2(moving_ink) * np.conj(np.fft.rfft2(reference_ink))
    dx, dy, _height = _peak(np.fft.irfft2(cross / (np.abs(cross) + 1e-6), s=reference.shape), max_shift(reference.shape))
    return dx, dy


def content_raster(raster: np.ndarray) -> np.ndarray:
    """White page of the same size with only the content of a straight ``raster``: no ruled lines, no shadows, no border strip.

    Darker than `tuning.ALIGN_CONTRAST_CAP` levels counts no more: a black pen must
    not outweigh the gray print of a scan. What `Aligner` compares.
    """
    contrast = content_contrast(raster)
    result = np.full(raster.shape, 255, dtype=np.uint8)
    top, left = (raster.shape[0] - contrast.shape[0]) // 2, (raster.shape[1] - contrast.shape[1]) // 2
    result[top : top + contrast.shape[0], left : left + contrast.shape[1]] = 255 - np.minimum(contrast, tuning.ALIGN_CONTRAST_CAP).round().astype(np.uint8)
    return result


class Aligner:
    """Finds how far scans of one page are shifted against a reference page, which is prepared only once.

    Works on content rasters (`content_raster`) of equal shape.
    """

    def __init__(self, reference: np.ndarray) -> None:
        self._shape = reference.shape
        self._spectrum = self._content_spectrum(reference)

    def fit(self, content: np.ndarray) -> tuple[float, float, float]:
        """Displacement ``(dx, dy)`` in pixels at which a scan's ``content`` covers most of the reference's, and how much (higher = more).

        A page or reference of nothing but paper or ruled lines says nothing about the
        place: ``(0.0, 0.0, 0.0)``, the page then stays where it is.
        """
        if content.shape != self._shape:
            raise ValueError("Aligner: Raster unterschiedlicher Größe")
        moving = self._content_spectrum(content)
        if self._spectrum is None or moving is None:
            return 0.0, 0.0, 0.0
        return correlation_peak(self._spectrum, moving, self._shape)

    @staticmethod
    def _content_spectrum(content: np.ndarray) -> np.ndarray | None:
        """Spectrum of a content raster's ink, ``None`` without any."""
        ink = 255.0 - content.astype(np.float32)
        return np.fft.rfft2(ink, s=fft_shape(ink.shape)) if ink.any() else None


def align_shift(reference: np.ndarray, moving: np.ndarray) -> tuple[float, float]:
    """Displacement ``(dx, dy)`` in pixels of the print on a scan ``moving`` against ``reference`` (`Aligner` for one comparison)."""
    dx, dy, _covered = Aligner(content_raster(reference)).fit(content_raster(moving))
    return dx, dy
