"""Scan-Werkstatt, Superseiten-Modus: every person's page at the current position, overlaid and edited together.

The session (`ScanWorkshopSession.superpage`, `_targets`) decides what an
edit changes; this mixin only draws. Drawing 30 pages per key press through
`render_edited_page` (a new PDF page each) would take seconds, so the
overlay keeps every page as a grayscale raster at `_CACHE_SCALE` (LRU) and
places it with `transform_raster` - the same `PageTransform` formula as the
written PDF - then merges with `dark_wins` (the Zuschnitt Superseite rule).
Pages not cached yet load in slices of `_LOAD_SECONDS`, with the progress on
the canvas; the single-page view stays the exact `render_edited_page` path.
"""

from __future__ import annotations

import time
from collections import OrderedDict

import fitz
import numpy as np

from app.adapters.gui.scan_workshop_texts import superpage_row
from app.infrastructure.imaging.page_raster import array_to_pixmap, dark_wins, fit_to_shape, rasterize_page, transform_raster
from app.infrastructure.pdf.page_editing import edit_transform

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.contracts.events import EventResult
from bw_gui.runtime import treeview_selection, ui

_CACHE_SCALE = 1.0
"""Cached raster resolution (px per point, 72 dpi) - enough for a fitted page; zooming in renders sharper rasters."""

_LOAD_SECONDS = 0.05
_CACHE_PAGES_PER_PERSON = 3
"""LRU size = persons × this: the current position plus neighbours stay, memory stays bounded (~0.5 MB per A4 page)."""


class MainWindowScanWorkshopSuperMixin:
    """Superseiten-Modus of the Scan-Werkstatt: toggle, overlay, labels and page list."""

    def _toggle_scan_superpage(self, _event=None):
        """Strg+U / button: switch between the single page and the Superseite (the position stays where possible)."""
        session = self._scan_session
        if not self._scan_active() or not session.set_superpage(not session.superpage):
            return None
        self._scan_view.superpage_button.configure(text="Einzelseite" if session.superpage else "Superseite")
        self._render_scan_workshop()
        return EventResult.HANDLED

    def _scan_super_scale(self, zoom_scale: float) -> float:
        """Cache resolution for a display scale: `_CACHE_SCALE`, or the next 0.5 step above it when zoomed in further."""
        return float(max(_CACHE_SCALE, np.ceil(zoom_scale * 2) / 2))

    def _scan_super_raster(self, pdf: str, page: int, scale: float) -> tuple[np.ndarray, float, float] | None:
        """Cached ``(raster, width pt, height pt)`` of an original page, or ``None`` if not loaded yet."""
        cache: OrderedDict = self._scan_view.super_cache
        key = (pdf, page, scale)
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        return None

    def _load_scan_super_rasters(self, wanted: list[tuple[str, int]], scale: float) -> int:
        """Load missing rasters for up to `_LOAD_SECONDS`; returns how many are still missing."""
        cache: OrderedDict = self._scan_view.super_cache
        missing = [(pdf, page) for pdf, page in wanted if (pdf, page, scale) not in cache]
        deadline = time.perf_counter() + _LOAD_SECONDS
        loaded = 0
        for pdf, page in missing:
            if time.perf_counter() > deadline:
                break
            document: fitz.Document = self._scan_document(pdf)
            rect = document.load_page(page - 1).rect
            cache[(pdf, page, scale)] = (rasterize_page(document, page, scale), float(rect.width), float(rect.height))
            loaded += 1
        limit = max(len(self._scan_session.pdfs) * _CACHE_PAGES_PER_PERSON, len(wanted))
        while len(cache) > limit:
            cache.popitem(last=False)
        return len(missing) - loaded

    def _scan_super_image(self, fit_of) -> tuple[fitz.Pixmap, bool] | None:
        """Overlay pixmap of the current position and whether every page there is deleted; ``None`` while loading.

        ``fit_of(width, height)`` is the view's fitted display scale for a page
        of that size (zoom included). Deleted pages are left out of the
        overlay unless all are deleted (then all are shown, greyed by the caller).
        """
        session, view = self._scan_session, self._scan_view
        pdfs = session.superpage_pdfs()
        if not pdfs:
            return None
        wanted = [(pdf, session.states[pdf].order[session.position - 1]) for pdf in pdfs]
        edits = [session.states[pdf].edit_for(page) for pdf, page in wanted]
        first = self._scan_document(wanted[0][0]).load_page(wanted[0][1] - 1).rect
        display = fit_of(*edit_transform(first.width, first.height, edits[0]).target_size)
        scale = self._scan_super_scale(display)
        left = self._load_scan_super_rasters(wanted, scale)
        if left:
            view.canvas.create_text(20, 20, anchor=ui.NW, text=f"Superseite wird geladen … {len(wanted) - left}/{len(wanted)} Seiten")
            view.pending_render = view.canvas.after(1, self._render_scan_workshop)
            return None
        all_deleted = all(edit.deleted for edit in edits)
        layers = []
        for (pdf, page), edit in zip(wanted, edits):
            if edit.deleted and not all_deleted:
                continue
            raster, width, height = self._scan_super_raster(pdf, page, scale)
            layers.append(transform_raster(raster, edit_transform(width, height, edit), scale, target_scale=display))
        shape = layers[0].shape
        return array_to_pixmap(dark_wins([fit_to_shape(layer, shape) for layer in layers])), all_deleted

    def _refresh_superpage_labels(self) -> str:
        """Superseite page list (one row per position) and the info text; returns the info text."""
        session, view = self._scan_session, self._scan_view
        pdfs = session.superpage_pdfs()
        info = f"Superseite · Seite {session.position}/{session.page_count_shown()} · {len(pdfs)} Person(en)"
        without = sum(1 for pdf in session.pdfs if pdf not in session.locked and pdf not in pdfs)
        if without:
            info += f" · {without} ohne diese Seite"
        if session.locked:
            info += f" · {len(session.locked)} gesperrt (nicht dabei)"
        tree = view.page_tree
        tree.delete(*tree.get_children())
        unlocked = [pdf for pdf in session.pdfs if pdf not in session.locked]
        for position in range(1, session.page_count_shown() + 1):
            pages = [(pdf, session.states[pdf].order[position - 1]) for pdf in unlocked if len(session.states[pdf].order) >= position]
            edits = [session.states[pdf].edit_for(page) for pdf, page in pages]
            slots = [session.slot_of.get(pdf, {}).get(page) for pdf, page in pages]
            notes = [session.note_for(pdf, page) for pdf, page in pages]
            iid = tree.insert("", ui.END, values=superpage_row(position, edits, slots, notes))
            if position == session.position:
                treeview_selection.set(tree, [iid], notify=True)
                tree.see(iid)
        return info
