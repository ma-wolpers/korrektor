from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import fitz

from korrektor.infrastructure.pdf.pdf_io import open_pdf, save_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly

KORREKTOR_STATS_PAGE_MARKER = "KORREKTOR_STATS_PAGE"
"""Annotation `subject` stamped onto a Korrektor-generated Statistikseite.

Read by `read_trailing_page_marker` so a caller can tell whether the last
page of a PDF is actually one Korrektor appended, rather than trusting
persisted JSON state (`StudentExam.stats_report_appended`) alone - the two
can disagree if the PDF was changed externally between sessions. Mirrors
the existing `KORREKTOR_MARKER:<annotation_id>` convention used for
correction annotations (`main_window_correction_markers_export.py`).
"""


def _save_and_replace_atomically(document: fitz.Document, target_path: Path) -> None:
    """Save ``document`` atomically to ``target_path`` (`save_pdf`) and always close it.

    The shared core behind `rewrite_pdf_atomically` (target = the file the
    document was opened from) and `write_pdf_copy_atomically` (target = a
    new export destination). The document was opened from bytes
    (`open_pdf`), so it holds no handle on the target and the replace never
    collides with it. On any exception ``target_path`` is left untouched,
    the temp file is gone and the exception is re-raised - never swallowed.
    """
    try:
        save_pdf(document, target_path, garbage=4, deflate=True)
    finally:
        close_quietly(document)


def rewrite_pdf_atomically(pdf_path: Path, mutate: Callable[[fitz.Document], None]) -> None:
    """Open `pdf_path`, let `mutate` edit it in place, then atomically replace the original.

    The technical SSOT for every safe PDF rewrite in this codebase (both
    the correction-annotation burn-in and the Statistikseite append/
    remove flows build on this). Lifecycle is deliberately explicit:

        open original from its bytes -> mutate(...) -> serialise
        -> atomic write next to the original -> close the document

    (`_save_and_replace_atomically` performs the save/close/replace half;
    see its docstring for the error-handling contract, which applies here
    unchanged.) If `mutate` itself raises, the freshly opened document is
    closed and the exception re-raised before any temp file is even
    written - callers decide how to report/roll back (see
    `main_window_correction_markers_export.py`'s `failures` collection, or
    the Statistikseite controller's batch rollback).
    """
    document = open_pdf(pdf_path)
    try:
        mutate(document)
    except Exception:
        document.close()
        raise
    _save_and_replace_atomically(document, pdf_path)


def write_pdf_copy_atomically(
    source_path: Path, destination_path: Path, mutate: Callable[[fitz.Document], None] | None = None
) -> None:
    """Write a (optionally mutated) copy of `source_path` to `destination_path`, atomically.

    `source_path` is only ever read from - this function never writes
    back to it, unlike `rewrite_pdf_atomically` where source and target
    are the same file. Used by the zentraler Exportmodus
    (`ui_intent_controller_batch_export.py`): the Klausur's working PDF is
    the source, a freshly chosen export path is the destination, and
    `mutate` (when given) applies the export-specific Statistikseite
    replacement and `flatten_annotations` before the copy is written. Shares
    `_save_and_replace_atomically` with `rewrite_pdf_atomically` - no
    second, diverging write strategy. Creates `destination_path`'s parent
    directory (e.g. a per-student export subfolder) if it does not exist
    yet (the atomic write does that).
    """
    document = open_pdf(source_path)
    try:
        if mutate is not None:
            mutate(document)
    except Exception:
        document.close()
        raise
    _save_and_replace_atomically(document, destination_path)


def read_trailing_page_bytes(pdf_path: Path) -> bytes | None:
    """Return the last page of `pdf_path` as a standalone one-page PDF's bytes, or `None` if empty.

    Used to capture "what was there before" ahead of a mutation, so an
    undo/redo can restore the exact previous page byte-for-byte instead of
    recomputing anything.
    """
    document = open_pdf(pdf_path)
    try:
        if document.page_count == 0:
            return None
        extracted = fitz.open()
        try:
            extracted.insert_pdf(document, from_page=document.page_count - 1, to_page=document.page_count - 1)
            return extracted.tobytes()
        finally:
            extracted.close()
    finally:
        document.close()


def read_trailing_page_marker(pdf_path: Path) -> str | None:
    """Return the last page's Korrektor marker `subject`, or `None` if it has none.

    Purely a factual read - whether that means "consistent", "safe to
    replace", or "needs a diagnostic" is a decision for the caller
    (`ui_intent_controller_student_result_pdf_export.py`), not this
    module.
    """
    document = open_pdf(pdf_path)
    try:
        return KORREKTOR_STATS_PAGE_MARKER if ends_with_stats_page(document) else None
    finally:
        document.close()


def ends_with_stats_page(document: fitz.Document) -> bool:
    """Whether the last page carries the Korrektor marker of an Auswertungsseite (also for an already open PDF)."""
    if document.page_count == 0:
        return False
    page = document.load_page(document.page_count - 1)
    return any(str((annot.info or {}).get("subject", "")) == KORREKTOR_STATS_PAGE_MARKER for annot in page.annots() or [])


def drop_trailing_page(document: fitz.Document) -> None:
    """Delete `document`'s last page if it has one, purely mechanically - no consistency check.

    The one in-memory "remove the Statistikseite" step, shared by
    `stamp_marked_stats_page` (replace), `remove_trailing_page` (rewrite of
    the Klausur-PDF itself) and the zentraler Exportmodus without any
    Auswertungs-Baustein (export copy without its old Statistikseite).
    Whether the last page really is a Korrektor page is the caller's
    decision (`read_trailing_page_marker`).
    """
    if document.page_count > 0:
        document.delete_page(document.page_count - 1)


def stamp_marked_stats_page(document: fitz.Document, page_pdf_bytes: bytes, *, replace_existing: bool) -> None:
    """Insert `page_pdf_bytes` as `document`'s new last page, stamped with the Korrektor marker.

    Purely mechanical: if `replace_existing`, the current last page is
    deleted first; the new page is always inserted at the end and stamped
    with `KORREKTOR_STATS_PAGE_MARKER`. Does not decide *whether*
    replacing is currently safe - the caller must already have
    established that (via `read_trailing_page_marker`) before calling
    this. Shared between `append_marked_stats_page` (rewrites the
    Klausur-PDF itself) and the zentraler Exportmodus's export-copy
    mutation (`ui_intent_controller_batch_export.py`) - both need the
    identical "replace-or-append, then stamp" mechanics. The export copy
    loses the marker again in `flatten_annotations`.
    """
    if replace_existing:
        drop_trailing_page(document)
    source = fitz.open(stream=page_pdf_bytes, filetype="pdf")
    try:
        document.insert_pdf(source, from_page=0, to_page=0, start_at=-1)
    finally:
        source.close()
    page = document.load_page(document.page_count - 1)
    annot = page.add_text_annot(fitz.Point(2, 2), "")
    annot.set_info(title="Korrektor", subject=KORREKTOR_STATS_PAGE_MARKER, content="")
    annot.update()


def flatten_annotations(document: fitz.Document) -> None:
    """Burn all annotations and form fields into the page content of `document`, for good.

    Makes an export copy look the same in every viewer: there is nothing
    left that a viewer could hide, restyle or let someone edit. Removes the
    `KORREKTOR_STATS_PAGE_MARKER` annotations first - a marker is bookkeeping
    for the Klausur-PDF, and baking it would print its note icon onto the
    Statistikseite. Links stay clickable (they are no visible content).

    Read the result only after saving and reopening - the document still
    in memory shows baked content twice, the saved file does not
    (`test_flatten_*`).

    GRENZE: Foreign comments (e.g. sticky notes from another PDF program)
    keep only their visible part; the note icon stays, its text is lost.
    Annotations with the Hidden flag disappear.
    """
    for page in document:
        for annot in list(page.annots() or []):
            if str((annot.info or {}).get("subject", "")) == KORREKTOR_STATS_PAGE_MARKER:
                page.delete_annot(annot)
    document.bake()


def append_marked_stats_page(pdf_path: Path, page_pdf_bytes: bytes, *, replace_existing: bool) -> None:
    """Append `page_pdf_bytes` as the last page of `pdf_path`, stamped with the Korrektor marker."""

    def _mutate(document: fitz.Document) -> None:
        stamp_marked_stats_page(document, page_pdf_bytes, replace_existing=replace_existing)

    rewrite_pdf_atomically(pdf_path, _mutate)


def remove_trailing_page(pdf_path: Path) -> None:
    """Delete the last page, purely mechanically - no consistency check (see module docstring)."""
    rewrite_pdf_atomically(pdf_path, drop_trailing_page)
