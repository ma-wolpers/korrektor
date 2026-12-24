"""Feedback after an export, the same for every Korrektor export.

Texts for errors, "saved under another name" and a failed opening come from
``bw_gui.dialogs.export_feedback``, so every program words them alike. This
module only decides *how* Korrektor shows them:

* Single file (`show_export_result`): error -> error message; success -> the
  caller's status line. Saved under another name (setting "Gesperrte Zieldatei" =
  "Als ‚Name (neu)‘ speichern") -> a message, never only the status line (bw-gui
  decision 46: no silent deviation).
* Batch (`batch_rejection_text`): the service wrote nothing because a target
  exists or two people got the same file name -> one text naming the files and
  the people, as before the switch to the service.
* PDF or folder could not be opened afterwards -> a warning
  (`warn_if_not_opened`); the files are written anyway.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from bw_gui.dialogs.export_feedback import export_error_text, post_export_error_text, published_elsewhere_text
from bw_gui.files import ExportResult

from korrektor.adapters.gui.dialog_services import messagebox

_PREFLIGHT_EXISTING = {"exists_refused"}


def show_export_result(
    result: ExportResult, requested: Path, *, failure_title: str, on_success: Callable[[Path], None]
) -> bool:
    """Show the outcome of a single-file export.

    Args:
        result: The service's result.
        requested: The file chosen in the save dialog.
        failure_title: Title of the error message, e.g. "Export fehlgeschlagen".
        on_success: Called with the path actually written (status line).

    Returns:
        ``True`` if a file was written, ``False`` after an error message.
    """
    if not result.artifacts:
        error = result.failures[0].error if result.failures else None
        messagebox.showerror(failure_title, export_error_text(error) if error is not None else "Es wurde nichts exportiert.")
        return False
    published = result.artifacts[0].path
    on_success(published)
    elsewhere = published_elsewhere_text(requested, published)
    if elsewhere:
        messagebox.showinfo("Unter anderem Namen gespeichert", elsewhere)
    warn_if_not_opened(result)
    return True


def batch_rejection_text(result: ExportResult, owners: Sequence[tuple[Path, str]]) -> str | None:
    """Why the service wrote nothing at all (existing targets, same file name twice, preflight error), or ``None``.

    Args:
        result: The service's batch result.
        owners: ``(target path, display name)`` per item, in item order - a list, not a
            mapping, because colliding items share their path.
    """
    if any(skip.reason == "duplicate_name" for skip in result.skipped):
        colliding = {str(skip.target).casefold() for skip in result.skipped if skip.reason == "duplicate_name"}
        groups: dict[str, tuple[Path, list[str]]] = {}
        for target, name in owners:  # one entry per colliding path (Windows: case-insensitive), first spelling shown
            key = str(target).casefold()
            if key in colliding:
                groups.setdefault(key, (target, []))[1].append(name)
        listed = [f"{path} ({' und '.join(names)})" for path, names in groups.values()]
        return "Namensschema ergibt für mehrere Personen denselben Dateinamen: " + ", ".join(listed)
    if any(skip.reason == "preflight_conflict" for skip in result.skipped) or (
        result.skipped and not result.artifacts and not result.failures
        and all(skip.reason in _PREFLIGHT_EXISTING for skip in result.skipped)
    ):
        existing = [str(skip.target) for skip in result.skipped if skip.reason in _PREFLIGHT_EXISTING]
        return "Diese Datei(en) existieren bereits im Zielordner: " + ", ".join(existing)
    preflight = [failure for failure in result.failures if failure.stage == "preflight"]
    if preflight and not result.artifacts:
        return export_error_text(preflight[0].error)
    return None


def failed_item_texts(result: ExportResult, owner_by_target: Mapping[Path, str]) -> list[str]:
    """``"<Person>: <Grund>"`` for every item that was not written after the preflight passed."""
    texts = [f"{_owner(owner_by_target, failure.target)}: {failure.error}" for failure in result.failures]
    texts += [
        f"{_owner(owner_by_target, skip.target)}: Die Datei gibt es inzwischen schon."
        for skip in result.skipped
        if skip.reason in _PREFLIGHT_EXISTING
    ]
    return texts


def written_owners(result: ExportResult, owner_by_target: Mapping[Path, str]) -> list[str]:
    """Display names of the people whose file was written, in item order."""
    return [_owner(owner_by_target, artifact.path) for artifact in result.artifacts]


def warn_if_not_opened(result: ExportResult) -> None:
    """Warn when the PDF or folder could not be opened afterwards (the export itself succeeded)."""
    not_opened = post_export_error_text(result.post_export)
    if not_opened:
        messagebox.showwarning("Nicht geöffnet", not_opened)


def _owner(owner_by_target: Mapping[Path, str], target: Path) -> str:
    """The person of ``target``; Windows paths compare case-insensitively, so look up by ``Path`` equality."""
    return owner_by_target.get(Path(target), Path(target).stem)
