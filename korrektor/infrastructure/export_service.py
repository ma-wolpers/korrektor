"""The one way Korrektor writes export files: ``bw_gui.files.ExportService``.

Every export (batch export, feedback reports, symbol legend, score CSV, grading
scales) hands over only *writers* that write the complete file to the path they
are given. The service

* checks **before** rendering whether a target is open in another program; by
  the setting "Gesperrte Zieldatei" it stops ("Fehler melden", default) or writes
  "Name (neu)" (bw-gui decisions 44/46) - only where an existing file may be
  replaced,
* writes into a hidden temp file next to the target and replaces the target only
  then (never a half file),
* opens a PDF (single file) or the target folder (batch) afterwards when "PDFs
  nach dem Export automatisch öffnen" is on.

Expected errors (lock, write protection, disk, declared content errors) end up in
the ``ExportResult``; programming errors of a writer propagate.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from bw_gui.files import BatchItem, ExportResult, ExportService, OnExisting, OnItemFailure

EXPORT_KINDS = ("pdf", "png", "jpg", "csv", "json")
"""Content kinds Korrektor exports (``configure_app`` in ``korrektor.app.run``)."""


def export_file_through_service(
    kind: str, target: Path, writer: Callable[[Path], None], *, service: ExportService | None = None
) -> ExportResult:
    """Write one export file through the service; an existing target is replaced (atomically).

    The save dialog already asked before overwriting, hence ``OnExisting.REPLACE``.

    Args:
        kind: Content kind from :data:`EXPORT_KINDS`.
        target: The file chosen in the save dialog.
        writer: Writes the complete file to the path it is given.
        service: Export service; ``None`` uses the configured app's (tests pass their own).
    """
    exporter = service or ExportService()
    return exporter.export_file(kind, Path(target), writer, on_existing=OnExisting.REPLACE)


def export_batch_through_service(
    kind: str,
    target_dir: Path,
    items: Sequence[BatchItem],
    *,
    expected_errors: Iterable[type[Exception] | object] = (),
    service: ExportService | None = None,
) -> ExportResult:
    """Write several export files into ``target_dir``; never overwrites anything.

    Same rule for every Korrektor batch (batch export, feedback reports): all
    targets are checked first (``preflight``); if one exists already or two items
    have the same name, **nothing** is written (``REFUSE``). Afterwards one
    person's failure does not stop the others (``CONTINUE``). Item names may carry
    one subfolder (``"Anna/Anna.pdf"``).

    Args:
        kind: Content kind from :data:`EXPORT_KINDS`.
        target_dir: The folder chosen by the user.
        items: One ``BatchItem`` per file.
        expected_errors: Writer exceptions that mean "this person's file cannot be made".
        service: Export service; ``None`` uses the configured app's.
    """
    exporter = service or ExportService()
    return exporter.export_batch(
        kind,
        Path(target_dir),
        items,
        on_existing=OnExisting.REFUSE,
        on_item_failure=OnItemFailure.CONTINUE,
        preflight=True,
        expected_errors=expected_errors,
    )
