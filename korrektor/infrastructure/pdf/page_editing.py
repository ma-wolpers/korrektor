"""Scan-Werkstatt PDF I/O: build edited pages from a source PDF (order, deletion, rotation, shift).

`render_edited_page` (preview) and `write_edited_pdf` (result) share
`_append_edited_page`, so what the preview shows is exactly what gets
written. Page numbers in the API are 1-based within the PDF; PyMuPDF's
0-based indices appear only in `_append_edited_page`. Only page content
and order are guaranteed (no links, form fields or annotations - also not
Korrektor's own markers, which the PDF write-back writes again).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import fitz

from korrektor.core.domain.page_geometry import PageTransform, normalize_rotation
from korrektor.infrastructure.pdf.pdf_io import open_pdf, save_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly


@dataclass(frozen=True)
class PageEdit:
    """Edit of one *original* page (keyed by its original number): rotation, scale, deletion and shift, independent.

    ``rotation_deg`` clockwise around the page center; ``scale`` enlarges
    (> 1) or shrinks the content around the center (only the Auto-Justierung
    with the printed Blattwerk exam sets it, `PageTransform`); ``offset_x_pt``/
    ``offset_y_pt`` shift the (rotated, scaled) content in points on the
    edited page, positive = right/down; ``deleted`` drops the page. The
    default instance means "unchanged".
    """

    rotation_deg: float = 0.0
    deleted: bool = False
    offset_x_pt: float = 0.0
    offset_y_pt: float = 0.0
    scale: float = 1.0

    @property
    def is_shifted(self) -> bool:
        """True if the content is moved."""
        return abs(self.offset_x_pt) > 1e-9 or abs(self.offset_y_pt) > 1e-9

    @property
    def is_scaled(self) -> bool:
        """True if the content is enlarged or shrunk."""
        return abs(self.scale - 1.0) > 1e-9

    @property
    def changes_geometry(self) -> bool:
        """True if the content is turned, scaled or shifted (what the Scan-Werkstatt lists as "geändert")."""
        return bool(self.rotation_deg) or self.is_shifted or self.is_scaled


@dataclass(frozen=True)
class PageSource:
    """Where a page lies that is not from the edited PDF itself: page ``page_number`` (1-based) of the file ``path``."""

    path: Path
    page_number: int


def edit_transform(width: float, height: float, edit: PageEdit) -> PageTransform:
    """`PageTransform` of a visible source page of ``width``×``height`` points under ``edit`` (the one place this is built)."""
    return PageTransform(float(width), float(height), normalize_rotation(edit.rotation_deg), edit.offset_x_pt, edit.offset_y_pt, edit.scale)


def source_transform(source: fitz.Document, page_number: int, edit: PageEdit) -> PageTransform:
    """`PageTransform` of original page ``page_number`` (1-based) under ``edit``."""
    rect = source.load_page(page_number - 1).rect
    return edit_transform(rect.width, rect.height, edit)


def _append_edited_page(target: fitz.Document, source: fitz.Document, page_number: int, edit: PageEdit) -> None:
    """Append original page ``page_number`` (1-based) of ``source`` to ``target`` as edited.

    Pages neither rotated, scaled nor shifted are copied as they are
    (``/Rotate`` kept, annotations dropped). Otherwise a new page of the
    target size shows the visible source content rotated clockwise around the
    center (`show_pdf_page` rotates counter-clockwise, hence the sign), scaled
    by ``edit.scale`` (the drawing box is that much larger or smaller) and
    shifted by the offset; what lies outside the page is clipped.

    `show_pdf_page` does not support a source page carrying ``/Rotate``
    (scanners often store pages that way): it draws the unrotated content
    and clips the wrong area, so every rotated or shifted scan page turned
    by that extra ``/Rotate`` (typically 90°). Such pages are therefore
    drawn from an upright copy (`_upright_copy`) that looks identical.
    """
    rotation = normalize_rotation(edit.rotation_deg)
    if rotation == 0.0 and not edit.is_shifted and not edit.is_scaled:
        target.insert_pdf(source, from_page=page_number - 1, to_page=page_number - 1, links=False, annots=False, widgets=False)
        return
    transform = source_transform(source, page_number, edit)
    width, height = transform.target_size
    page = target.new_page(width=width, height=height)
    box = fitz.Rect(*transform.bounding_box_of_rotated_source())
    if not source.load_page(page_number - 1).rotation:
        page.show_pdf_page(box, source, page_number - 1, rotate=-rotation)
        return
    upright = _upright_copy(source, page_number)
    try:
        page.show_pdf_page(box, upright, 0, rotate=-rotation)
    finally:
        close_quietly(upright)


def _upright_copy(source: fitz.Document, page_number: int) -> fitz.Document:
    """One-page copy of original page ``page_number`` (1-based) with ``/Rotate`` removed, looking exactly as before.

    `Page.remove_rotation` prepends a de-rotation to the copy's content and
    swaps its mediabox, so the copy's unrotated content equals the visible
    page; the source document stays untouched. The caller closes the copy.
    """
    upright = fitz.open()
    upright.insert_pdf(source, from_page=page_number - 1, to_page=page_number - 1, links=False, annots=False, widgets=False)
    upright[0].remove_rotation()
    return upright


def render_edited_page(source: fitz.Document, page_number: int, edit: PageEdit, zoom: float) -> fitz.Pixmap:
    """Pixmap of original page ``page_number`` as it will look after editing (Scan-Werkstatt preview)."""
    single = fitz.open()
    try:
        _append_edited_page(single, source, page_number, edit)
        return single.load_page(0).get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    finally:
        close_quietly(single)


def write_edited_pdf(
    source_path: Path, order: Sequence[int], edits: Mapping[int, PageEdit], target_path: Path,
    added: Mapping[int, PageSource] | None = None,
) -> int:
    """Write the edited PDF to ``target_path`` and return its page count.

    ``order`` lists original page numbers (1-based) in the new order;
    ``edits`` is keyed by original page number. Deleted pages are skipped.
    ``added`` says which numbers stand for a page of another file (a backup).
    The sources are read from their bytes and always closed; ``target_path`` is
    written atomically (`save_pdf`; callers still write to a temporary name
    first, `pdf_replacement` swaps it in).
    """
    documents = {source_path: open_pdf(source_path)}
    target = fitz.open()
    try:
        for page_number in order:
            edit = edits.get(page_number, PageEdit())
            if edit.deleted:
                continue
            source = (added or {}).get(page_number, PageSource(source_path, page_number))
            if source.path not in documents:
                documents[source.path] = open_pdf(source.path)
            _append_edited_page(target, documents[source.path], source.page_number, edit)
        if target.page_count == 0:
            raise ValueError(f"{source_path.name}: alle Seiten wären gelöscht")
        save_pdf(target, target_path)
        return target.page_count
    finally:
        close_quietly(target)
        for document in documents.values():
            close_quietly(document)
