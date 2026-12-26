"""Connected ink areas of a raster in plain numpy (no scipy/OpenCV dependency)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Components:
    """Bounding boxes and pixel counts of the connected areas, sorted by ``top``; ``right``/``bottom`` are exclusive."""

    left: np.ndarray
    top: np.ndarray
    right: np.ndarray
    bottom: np.ndarray
    area: np.ndarray

    def select(self, keep: np.ndarray) -> Components:
        """The areas chosen by a mask or an index array."""
        return Components(self.left[keep], self.top[keep], self.right[keep], self.bottom[keep], self.area[keep])

    @property
    def width(self) -> np.ndarray:
        """Width of every box."""
        return self.right - self.left

    @property
    def height(self) -> np.ndarray:
        """Height of every box."""
        return self.bottom - self.top


def _touching_runs(row: np.ndarray, start: np.ndarray, end: np.ndarray, stride: int) -> tuple[np.ndarray, np.ndarray]:
    """Index pairs of runs in neighbouring rows that touch, diagonally included."""
    first = np.searchsorted(row * stride + end, (row + 1) * stride + start, side="left")
    last = np.searchsorted(row * stride + start, (row + 1) * stride + end, side="right")
    count = np.maximum(last - first, 0)
    above = np.repeat(np.arange(row.size), count)
    offset = np.arange(above.size) - np.repeat(np.cumsum(count) - count, count)
    return above, np.repeat(first, count) + offset


def _merged_labels(size: int, one: np.ndarray, other: np.ndarray) -> np.ndarray:
    """Smallest member of the group every run belongs to: labels sink along the pairs until nothing changes."""
    label = np.arange(size)
    while True:
        lowest = np.minimum(label[one], label[other])
        updated = label.copy()
        np.minimum.at(updated, label[one], lowest)
        np.minimum.at(updated, label[other], lowest)
        while not np.array_equal(jumped := updated[updated], updated):
            updated = jumped
        if np.array_equal(updated, label):
            return label
        label = updated


def find_components(mask: np.ndarray) -> Components:
    """Connected areas (8 neighbours) of a boolean raster.

    Works on runs of inked pixels per row instead of single pixels, so a page
    of handwriting needs a few hundredths of a second.
    """
    height, width = mask.shape
    padded = np.zeros((height, width + 1), dtype=np.int8)
    padded[:, :width] = mask
    change = np.flatnonzero(np.diff(padded.ravel(), prepend=0))
    stride = width + 1
    row, start = np.divmod(change[::2], stride)
    end = change[1::2] - row * stride  # exclusive; the added column ends every run inside its row
    if not row.size:
        empty = np.zeros(0, dtype=np.int64)
        return Components(empty, empty, empty, empty, empty)
    label = _merged_labels(row.size, *_touching_runs(row, start, end, stride + 1))
    group, member = np.unique(label, return_inverse=True)
    left = np.full(group.size, width)
    right = np.zeros(group.size, dtype=np.int64)
    bottom = np.zeros(group.size, dtype=np.int64)
    np.minimum.at(left, member, start)
    np.maximum.at(right, member, end)
    np.maximum.at(bottom, member, row + 1)
    area = np.bincount(member, weights=end - start).astype(np.int64)
    return Components(left, row[group], right, bottom, area)
