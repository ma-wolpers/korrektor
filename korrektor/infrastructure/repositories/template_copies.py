"""Copy the printed exam PDFs a new catalog link points to into the exam folder, before the exam file names them.

`grading_catalog.CatalogLink.template_sources` holds, for a link just read from its
source, ``{relative name in the exam folder: absolute path of the PDF}``. The name
already carries the PDF's content hash (`print_layout.template_name`), so:

* a copy that exists already is the same PDF and is left alone (re-reading an
  unchanged exam copies nothing);
* a source PDF that changed between reading and saving gives a copy with another hash.
  It is removed again and saving stops with `validation.TemplateCopyError` ("read again"), so the
  exam never names a copy that is not what was read.

`JsonExamRepository.save_exam` calls `store_template_copies` before it writes the exam
file: a failed copy leaves the exam file as it was (no half state), the controller
shows the message (`_save_exam_guarded`). Copies are never deleted here (GRENZE in
`print_layout`); undo and redo only switch the name in the exam file.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from bw_gui.files import FileServiceError, OnExisting, copy_file, delete_file, query, read_bytes

from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.print_layout import PrintLayout
from korrektor.core.domain.validation import TemplateCopyError


def stored_template(exam: ExamProject) -> Path | None:
    """The exam's copy of its printed exam, if regions can be placed from its layout; else ``None`` (`_stored_copy`).

    The one rule for "Mit Blattwerk-Klausur" (Auto-Justierung) and "Bereiche aus
    Blattwerk" (Zuschnitt): the layout is usable (`PrintLayout.is_usable`: status ok,
    a copy name) and the copy lies in the exam folder. An outdated or missing
    layout never counts - its boxes no longer describe the print. A folder moved
    without its ``.korrektor_vorlage`` simply has none.
    """
    link = exam.catalog_link
    return _stored_copy(exam, link.layout if link is not None else None)


def stored_solution(exam: ExamProject) -> Path | None:
    """The exam's copy of its printed solution for the module "Lösung" of the correction; else ``None``.

    Same rule as `stored_template`, applied to the solution's own layout: an
    outdated or missing solution PDF shows no solution (its boxes no longer fit
    the print), an exam without a solution export has none.
    """
    link = exam.catalog_link
    return _stored_copy(exam, link.solution_layout if link is not None else None)


def _stored_copy(exam: ExamProject, layout: PrintLayout | None) -> Path | None:
    """The copy ``layout`` names, if the layout is usable (`PrintLayout.is_usable`) and the copy lies in the exam folder."""
    if layout is None or not layout.is_usable:
        return None
    path = Path(exam.folder_path) / layout.template
    return path if query.is_file(path) else None

def store_template_copies(folder: Path, link: CatalogLink | None) -> CatalogLink | None:
    """Copy every pending template of ``link`` into ``folder``; the link without pending copies.

    Args:
        folder: The exam folder.
        link: The exam's link, ``None`` for none.

    Returns:
        ``link`` itself when nothing is pending, else an equal link without
        ``template_sources`` (what the exam keeps after saving).

    Raises:
        TemplateCopyError: A source is gone or unreadable, the folder is not writable,
            or the source changed since it was read.
    """
    if link is None or not link.template_sources:
        return link
    for name, source in link.template_sources.items():
        _copy_one(folder / name, Path(source), expected=Path(name).parent.name)
    return link.without_template_sources()


def _copy_one(target: Path, source: Path, *, expected: str) -> None:
    """Copy ``source`` to ``target`` unless it is there; check the copy's hash starts with ``expected``."""
    if query.is_file(target):
        return
    try:
        copy_file(source, target, on_existing=OnExisting.REFUSE, preserve_metadata=False)
        digest = hashlib.sha256(read_bytes(target)).hexdigest()
    except FileServiceError as exc:
        raise TemplateCopyError(f"Die Vorlage {source.name} ließ sich nicht in den Klausurordner kopieren:\n{exc}") from exc
    if not digest.startswith(expected):
        delete_file(target, missing_ok=True)
        raise TemplateCopyError(
            f"{source.name} hat sich seit dem Einlesen geändert. Bitte die Blattwerk-Klausur neu einlesen."
        )
