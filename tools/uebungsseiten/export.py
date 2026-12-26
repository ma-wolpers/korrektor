"""Render pages and write them as images without the part above the cut.

The export is made of pixels on purpose: a cropped PDF would only *hide* the name
area, text and image would still be in the file. The preview uses the same
`render_page`, so the window shows exactly what is exported.

Folder layout (read by the later analysis)::

    Übungsseiten 2026-12-26 15-30/
        d001_s001.jpg      document 1, page 1 (numbers only, never a file name)
        seiten.json        per image: numbers, page size and cut in PDF points

PDF points on the original page = pixel / ``dpi`` * 72, plus ``schnitt_pt`` vertically.
"""

from __future__ import annotations

import io
import math
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

import fitz
from bw_gui.files import BatchItem, BroadExpectedError, ExportResult, atomic_write_json, bytes_writer
from PIL import Image

from korrektor.infrastructure.export_service import export_batch_through_service
from tools.uebungsseiten.session import PracticePage

EXPORT_DPI = 200
JPEG_QUALITY = 92
MANIFEST_NAME = "seiten.json"
RENDER_ERRORS = (RuntimeError, fitz.mupdf.FzErrorBase)
"""What PyMuPDF raises for a page it cannot draw (its own and MuPDF's exceptions)."""
_POINTS_PER_INCH = 72


def render_page(page: PracticePage, scale: float) -> fitz.Pixmap:
    """The visible page in colour at ``scale`` pixels per point, without annotations (Korrektor's marks)."""
    return page.pdf.load_page(page.pdf_page - 1).get_pixmap(
        matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False, annots=False
    )


def page_size(page: PracticePage) -> tuple[float, float]:
    """Width and height of the visible page in PDF points."""
    rect = page.pdf.load_page(page.pdf_page - 1).rect
    return rect.width, rect.height


def image_name(page: PracticePage) -> str:
    """File name of the exported page: numbers only."""
    return f"d{page.document:03d}_s{page.document_page:03d}.jpg"


def cut_jpeg(pixmap: fitz.Pixmap, first_row: int) -> bytes:
    """The image from ``first_row`` downwards as JPEG bytes; the rows above are not in the data any more."""
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    buffer = io.BytesIO()
    image.crop((0, first_row, pixmap.width, pixmap.height)).save(
        buffer, format="JPEG", quality=JPEG_QUALITY, subsampling=0, dpi=(EXPORT_DPI, EXPORT_DPI)
    )
    return buffer.getvalue()


def cut_row(page: PracticePage, height: int) -> int:
    """First pixel row that is kept in an image of ``height`` rows (rounded down the page, never into the name area)."""
    return 0 if page.cut is None else min(height - 1, math.ceil(page.cut * height))


def default_folder_name(now: datetime) -> str:
    """Name of the new export folder, unique per minute."""
    return f"Übungsseiten {now:%Y-%m-%d %H-%M}"


def export_pages(
    pages: Sequence[PracticePage], folder: Path, on_progress: Callable[[int], None] = lambda done: None
) -> ExportResult:
    """Write one JPEG per page plus the manifest into the new ``folder``.

    Args:
        pages: The pages to write (dropped ones already left out).
        folder: Target folder; files that exist there are never overwritten.
        on_progress: Called with the running number before each page is rendered.

    Returns:
        The batch result; the manifest lists exactly the images that were written.

    Raises:
        FileServiceError: the manifest could not be written.
    """
    scale = EXPORT_DPI / _POINTS_PER_INCH
    entries: dict[str, dict[str, object]] = {}

    def _writer(number: int, page: PracticePage) -> Callable[[Path], None]:
        def _write(target: Path) -> None:
            on_progress(number)
            pixmap = render_page(page, scale)
            row = cut_row(page, pixmap.height)
            bytes_writer(cut_jpeg(pixmap, row))(target)
            width, height = page_size(page)
            entries[image_name(page)] = {
                "datei": image_name(page),
                "dokument": page.document,
                "seite": page.document_page,
                "breite_pt": round(width, 2),
                "hoehe_pt": round(height, 2),
                "schnitt_pt": round(row / scale, 2),
            }

        return _write

    result = export_batch_through_service(
        "jpg",
        folder,
        [BatchItem(image_name(page), _writer(number, page)) for number, page in enumerate(pages, start=1)],
        expected_errors=[BroadExpectedError(error, "PyMuPDF kann die Seite nicht darstellen") for error in RENDER_ERRORS],
    )
    if result.artifacts:
        written = [entries[artifact.path.name] for artifact in result.artifacts]
        atomic_write_json(folder / MANIFEST_NAME, {"format": 1, "dpi": EXPORT_DPI, "seiten": written})
    return result
