from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path, PureWindowsPath
from typing import Protocol

import fitz
from bw_gui.files import (
    FileAlreadyExistsError,
    FileServiceError,
    OnExisting,
    delete_empty_dir,
    delete_file,
    ensure_dir,
    query,
)

from korrektor.infrastructure.pdf.pdf_io import open_pdf, save_pdf
from korrektor.infrastructure.pdf.pdf_sources import close_quietly


class SplitOutputSpec(Protocol):
    """What `write_split_outputs` needs per output file (e.g. the domain's ``PlannedSplitFile``).

    ``filename`` is a path relative to the output folder: a plain filename
    (``"Anna.pdf"``) or one subfolder plus filename (``"Bio 10b/Anna.pdf"``,
    one folder per exam in the Klausur-Zuordnung). ``page_ranges`` are
    1-indexed, inclusive ``(start, end)`` pages of the source document,
    written in the given order.
    """

    filename: str
    page_ranges: Sequence[tuple[int, int]]


class SplitWriteError(Exception):
    """Writing a split output failed; everything already written was rolled back as far as possible.

    ``cause`` is the original exception. ``leftover_files`` lists files of
    this call that could not be deleted during rollback (empty when the
    rollback was complete) - the GUI tells the user to check them.
    """

    def __init__(self, cause: BaseException, leftover_files: list[Path]) -> None:
        """Store the original error and the files the rollback could not remove."""
        super().__init__(str(cause))
        self.cause = cause
        self.leftover_files = leftover_files


def write_split_outputs(
    source_document: fitz.Document, outputs: Sequence[SplitOutputSpec], output_dir: Path
) -> list[Path]:
    """Write one PDF per output spec from ``source_document`` into ``output_dir``; return the written paths.

    An output may consist of several page ranges (sections with the same
    name merged into one file); they are appended in the given order.

    Guarantees, because a half-finished split is worse than none:

    - **Input check first**: duplicate paths (case-insensitive, as on
      Windows), paths that are absolute, contain ``.``/``..`` or more than
      one subfolder, outputs without ranges and ranges outside the document
      raise ``ValueError`` before anything is written.
    - **Collision preflight**: if any destination already exists, nothing is
      written and `FileAlreadyExistsError` names the colliding files - never
      a silent overwrite. Each file is also written with ``REFUSE``, so a
      file that appears after the preflight is not overwritten either (that
      output then fails like any other).
    - **All or nothing**: every output is written atomically (`save_pdf`), so
      a failed one leaves no half file and no file of someone else is
      touched. If writing any output fails, every file written by this call
      is deleted again, every subfolder this call created is removed if
      empty, and `SplitWriteError` is raised; files that could not be
      deleted are reported in ``leftover_files`` instead of being silently
      ignored.

    Ownership: ``source_document`` belongs to the caller and is only read,
    never closed; every target document created here is always closed.
    Only page content and order are copied (``links=False, widgets=False``).
    PyMuPDF's 0-based page indices are confined to this function.
    """
    _validate_outputs(source_document.page_count, outputs)
    ensure_dir(output_dir)
    destinations = [output_dir / output.filename for output in outputs]

    colliding = [output.filename for output, path in zip(outputs, destinations) if query.exists(path)]
    if colliding:
        raise FileAlreadyExistsError(
            "Diese Datei(en) existieren bereits im Zielordner und würden überschrieben: " + ", ".join(colliding),
            path=output_dir,
        )

    written: list[Path] = []
    created_folders: list[Path] = []
    for destination, output in zip(destinations, outputs):
        new_document = None
        try:
            if not query.exists(destination.parent):
                ensure_dir(destination.parent)
                created_folders.append(destination.parent)
            new_document = fitz.open()
            _copy_ranges(new_document, source_document, output.page_ranges)
            save_pdf(new_document, destination, on_existing=OnExisting.REFUSE)
        except Exception as exc:
            close_quietly(new_document)
            leftovers = remove_files(written)
            _remove_empty_folders(created_folders)
            raise SplitWriteError(exc, leftovers) from exc
        close_quietly(new_document)
        written.append(destination)
    return written


def append_ranges(source_document: fitz.Document, page_ranges: Sequence[tuple[int, int]], original: Path, target: Path) -> int:
    """Write ``original`` plus ``page_ranges`` of ``source_document`` at its end to ``target``; return the new page count.

    ``original`` is only read (the caller swaps ``target`` in,
    `pdf_replacement`). Its pages stay exactly as they are, burnt-in marks
    included; the ranges follow the conventions of `write_split_outputs`.
    """
    document = open_pdf(original)
    try:
        _copy_ranges(document, source_document, page_ranges)
        save_pdf(document, target)
        return document.page_count
    finally:
        close_quietly(document)


def _copy_ranges(target: fitz.Document, source: fitz.Document, page_ranges: Sequence[tuple[int, int]]) -> None:
    """Append the 1-indexed inclusive ``page_ranges`` of ``source`` to ``target``.

    ``final=False`` keeps PyMuPDF's graft map (source objects/resources
    already copied into ``target`` and their target xrefs) alive until the
    last range of the same source, so shared resources are referenced again
    instead of being copied once per range. It is an optimization only;
    correctness does not depend on it.
    """
    last_index = len(page_ranges) - 1
    for index, (start, end) in enumerate(page_ranges):
        target.insert_pdf(
            source,
            from_page=start - 1,
            to_page=end - 1,
            links=False,
            widgets=False,
            final=index == last_index,
        )


def _validate_outputs(page_count: int, outputs: Sequence[SplitOutputSpec]) -> None:
    """Reject duplicate filenames, empty outputs and out-of-document ranges before anything is written."""
    seen: set[str] = set()
    for output in outputs:
        # Raw split on purpose: PureWindowsPath would silently collapse "./".
        parts = output.filename.replace("\\", "/").split("/")
        if (
            PureWindowsPath(output.filename).anchor
            or not 1 <= len(parts) <= 2
            or any(part in ("", ".", "..") for part in parts)
        ):
            raise ValueError(f"Ungültiger Ziel-Pfad: {output.filename}")
        key = "/".join(parts).casefold()
        if key in seen:
            raise ValueError(f"Doppelter Ziel-Dateiname: {output.filename}")
        seen.add(key)
        if not output.page_ranges:
            raise ValueError(f"Keine Seiten für {output.filename}.")
        for start, end in output.page_ranges:
            if not (1 <= start <= end <= page_count):
                raise ValueError(f"Ungültiger Seitenbereich {start}-{end} für {output.filename} (1..{page_count}).")


def remove_files(paths: list[Path]) -> list[Path]:
    """Delete ``paths`` where present; return the ones that still exist afterwards."""
    leftovers: list[Path] = []
    for path in paths:
        try:
            delete_file(path, missing_ok=True)
        except FileServiceError:
            pass
        if query.exists(path):
            leftovers.append(path)
    return leftovers


def _remove_empty_folders(folders: list[Path]) -> None:
    """Remove the subfolders created by this call if they are empty (a leftover file keeps its folder)."""
    for folder in reversed(folders):
        try:
            delete_empty_dir(folder, missing_ok=True)
        except FileServiceError:
            pass

