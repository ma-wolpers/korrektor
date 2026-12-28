"""Contact sheets of the new pages of a scrambled exam, for the look before the originals are deleted.

A sheet shows the same Bereich of several persons side by side: names tend to
stand at the same place, so an odd one out is seen quickly. It draws the written
PDFs, not the plan for them - what is checked is what will be kept.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

import fitz

from korrektor.core.domain.exam_anonymization import AnonymousPerson, AreaPage
from korrektor.core.domain.models import RegionBox
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly

PAGES_PER_SHEET = 8
_COLUMNS = 2
_GAP = 14
_MOST_ZOOM = 1.6
"""Small Bereiche are not blown up beyond this."""
_EDGE = (140, 140, 140)

Entry = tuple[AnonymousPerson, AreaPage]


@dataclass(frozen=True, slots=True)
class Tile:
    """One page on a sheet: where it lies in pixels and how much it is enlarged."""

    pair: AnonymousPerson
    page: AreaPage
    x: int
    y: int
    width: int
    height: int
    zoom: float

    def contains(self, x: int, y: int) -> bool:
        """Whether the pixel lies on this page."""
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height

    def clipped(self, x0: int, y0: int, x1: int, y1: int) -> tuple[int, int, int, int]:
        """The part of the dragged rectangle on this page, as left, top, right, bottom in pixels of the sheet."""
        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))
        return max(left, self.x), max(top, self.y), min(right, self.x + self.width), min(bottom, self.y + self.height)

    def box_of(self, x0: int, y0: int, x1: int, y1: int) -> RegionBox:
        """A `clipped` rectangle in coordinates of the page."""
        return RegionBox((x0 - self.x) / self.zoom, (y0 - self.y) / self.zoom, (x1 - self.x) / self.zoom, (y1 - self.y) / self.zoom)


def sheets_of(pages: Sequence[Entry]) -> list[list[Entry]]:
    """Split the pages (sorted by Bereich) into sheets; every sheet shows one Bereich only."""
    sheets = []
    for _number, group in groupby(pages, key=lambda entry: entry[1].page_number):
        entries = list(group)
        sheets += [entries[start:start + PAGES_PER_SHEET] for start in range(0, len(entries), PAGES_PER_SHEET)]
    return sheets


def tiles_of(sheet: Sequence[Entry], width: int) -> tuple[list[Tile], int]:
    """Lay the pages out in two columns on ``width`` pixels; returns them and the height of the sheet."""
    column = max(1, (width - _GAP * (_COLUMNS + 1)) // _COLUMNS)
    tiles: list[Tile] = []
    top = _GAP
    for start in range(0, len(sheet), _COLUMNS):
        row = []
        for place, (pair, page) in enumerate(sheet[start:start + _COLUMNS]):
            zoom = min(column / page.size[0], _MOST_ZOOM)
            size = max(1, round(page.size[0] * zoom)), max(1, round(page.size[1] * zoom))
            row.append(Tile(pair, page, _GAP + place * (column + _GAP), top, *size, zoom))
        tiles += row
        top += max(tile.height for tile in row) + _GAP
    return tiles, top


def draw_sheet(folder: Path, tiles: Sequence[Tile], width: int, height: int, background: tuple[int, int, int]) -> bytes:
    """Draw the pages from the PDFs in ``folder``; returns the picture as PPM.

    Raises:
        FileServiceError: A PDF cannot be read.
    """
    sheet = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, width, height), False)
    sheet.set_rect(sheet.irect, background)
    for tile in tiles:
        document = open_pdf(folder / tile.pair.person.pdf_filename)
        try:
            picture = document[_index_of(tile)].get_pixmap(matrix=fitz.Matrix(tile.zoom, tile.zoom), colorspace=fitz.csRGB, alpha=False)
        finally:
            close_quietly(document)
        area = fitz.IRect(tile.x, tile.y, tile.x + tile.width, tile.y + tile.height)
        sheet.set_rect(fitz.IRect(area.x0 - 1, area.y0 - 1, area.x1 + 1, area.y1 + 1) & sheet.irect, _EDGE)
        picture.set_origin(tile.x, tile.y)
        sheet.copy(picture, area & picture.irect)
    return sheet.tobytes("ppm")


def _index_of(tile: Tile) -> int:
    """Position of the page in the PDF: pages missing in the scan have none there."""
    return tile.pair.pages.index(tile.page)
