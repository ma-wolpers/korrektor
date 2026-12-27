"""Handwritten characters of NIST Special Database 19, packed for fast access (training only, never in the repository).

Source: NIST Special Database 19, Handprinted Forms and Characters,
https://doi.org/10.18434/T4H01C. ``by_write.zip`` sorts 814 000 characters by
writer but does not say which character an image shows; ``by_class.zip`` does,
but forgets the writer. Both hold the same files, so the *directory* of
``by_class.zip`` (names, CRC-32, sizes - about 10 % of the download) is enough
to join them: `join_classes`.

`pack` writes a small store next to the download::

    bits.npy     all glyphs, cropped to their ink, packed to bits
    index.npy    per glyph: writer, character code, height, width, first byte
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image

GLYPHS_PER_CLASS = 4
"""At most this many samples of one character per writer; the database repeats digits far more often than letters."""

_ENTRY = re.compile(r"(?:by_class/)?([0-9a-f]{2})/.*\.png$")


def join_classes(class_directory: Path, by_write: Path) -> dict[str, dict[str, list[str]]]:
    """Writer -> character -> file names in ``by_write.zip``.

    Args:
        class_directory: Text file with one ``crc size name`` line per entry of ``by_class.zip``.
        by_write: The downloaded archive sorted by writer.

    Returns:
        Only images whose checksum and size belong to exactly one character
        (95 % of them; tiny strokes such as ``l`` and ``1`` collide).
    """
    classes: dict[tuple[str, str], set[str]] = defaultdict(set)
    with class_directory.open(encoding="utf-8") as lines:
        for line in lines:
            crc, size, name = line.rstrip("\n").split(" ", 2)
            if match := _ENTRY.match(name):
                classes[crc, size].add(match[1])
    writers: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    with zipfile.ZipFile(by_write) as archive:
        for entry in archive.infolist():
            found = classes.get((f"{entry.CRC:08x}", str(entry.file_size)), set())
            if entry.filename.endswith(".png") and len(found) == 1:
                writers[entry.filename.split("/")[2]][chr(int(next(iter(found)), 16))].append(entry.filename)
    return writers


_archive: zipfile.ZipFile | None = None
"""The archive of this worker process: its directory of 814 000 entries takes seconds to read, so it is opened once."""


def _open_archive(path: Path) -> None:
    """Start a worker process."""
    global _archive
    _archive = zipfile.ZipFile(path)


def _read_writer(job: tuple[int, dict[str, list[str]]]) -> list[tuple[int, int, np.ndarray]]:
    """Decode the glyphs of one writer, cropped to their ink."""
    number, characters = job
    glyphs = []
    for character, names in characters.items():
        for name in names[:GLYPHS_PER_CLASS]:
            ink = np.asarray(Image.open(io.BytesIO(_archive.read(name))).convert("L")) < 128
            rows, columns = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
            if rows.size > 3:
                glyphs.append((number, ord(character), ink[rows[0] : rows[-1] + 1, columns[0] : columns[-1] + 1]))
    return glyphs


def pack(class_directory: Path, by_write: Path, target: Path, processes: int) -> None:
    """Write the glyph store into the folder ``target``."""
    writers = join_classes(class_directory, by_write)
    jobs = [(number, {c: list(n) for c, n in writers[name].items()}) for number, name in enumerate(sorted(writers))]
    index, parts, position = [], [], 0
    with Pool(processes, _open_archive, (by_write,)) as pool:
        for glyphs in pool.imap(_read_writer, jobs, chunksize=8):
            for writer, code, ink in glyphs:
                bits = np.packbits(ink)
                index.append((writer, code, *ink.shape, position))
                parts.append(bits)
                position += bits.size
    target.mkdir(parents=True, exist_ok=True)
    np.save(target / "bits.npy", np.concatenate(parts))
    np.save(target / "index.npy", np.array(index, dtype=np.int64))


class GlyphStore:
    """Read access to the packed glyphs by writer and character."""

    def __init__(self, folder: Path) -> None:
        self._bits = np.load(folder / "bits.npy", mmap_mode="r")
        self._index = np.load(folder / "index.npy")
        self._by_writer: dict[int, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
        for row, (writer, code) in enumerate(self._index[:, :2].tolist()):
            self._by_writer[writer][chr(code)].append(row)

    def writers(self, *, held_back: bool) -> list[int]:
        """Writers with all digits and most letters; every tenth is held back for the test and never trained on."""
        return [w for w, c in self._by_writer.items() if (w % 10 == 0) == held_back and len(c) >= 40 and all(d in c for d in "0123456789")]

    def characters(self, writer: int) -> dict[str, list[int]]:
        """Rows of the writer's glyphs per character."""
        return self._by_writer[writer]

    def glyph(self, row: int) -> np.ndarray:
        """One glyph as a boolean image, cropped to its ink (300 dpi, a digit is about 45 px high)."""
        _writer, _code, height, width, first = self._index[row]
        size = int(height * width)
        return np.unpackbits(self._bits[first : first + (size + 7) // 8], count=size).reshape(height, width).astype(bool)

    def digit_height(self, writer: int) -> float:
        """Median height of the writer's digits: the unit all artificial lines are scaled by."""
        rows = [row for digit in "023456789" for row in self._by_writer[writer][digit]]
        return float(np.median(self._index[rows, 2]))

    def __iter__(self) -> Iterator[int]:
        return iter(self._by_writer)
