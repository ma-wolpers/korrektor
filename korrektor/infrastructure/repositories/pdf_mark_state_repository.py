"""What was last written into each working PDF of an exam folder (``korrektor_pdf_marks.json``).

One entry per PDF: the marks fingerprint it was written with
(`pdf_mark_fingerprint`), the file's ``mtime_ns`` and ``size`` right after that
write, and the ids of the marks that were left out (outside their bounds). A PDF
is **pending** - it has to be rewritten - when its fingerprint differs or the
file was changed since (another mtime or size: the Scan-Werkstatt, a restore,
the cloud client). This is a derived cache, not exam data: no undo step, not in
the exam JSON (it would conflict with ``updated_at`` and undo); losing it only
costs one rewrite per PDF.

A PDF without an entry and without marks is checked once for old stamps
(written before this file existed): none -> recorded as current without
rewriting it, so an untouched PDF is never rewritten just because the file is new.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from bw_gui.files import FileMissingError, atomic_write_json, file_entry, query, read_json_or_default

from korrektor.core.domain.pdf_mark_fingerprint import PdfMarks
from korrektor.infrastructure.pdf.mark_writeback import pdf_has_marker_stamps

STATE_FILENAME = "korrektor_pdf_marks.json"


@dataclass(frozen=True, slots=True)
class WrittenMarks:
    """State of one PDF after its last write."""

    fingerprint: str
    mtime_ns: int
    size: int
    outside_ids: tuple[str, ...] = ()


def _stat(path: Path) -> tuple[int, int]:
    """``(mtime_ns, size)`` of an existing PDF (callers checked it or just wrote it).

    Raises:
        FileMissingError: The PDF is gone.
        FileServiceError: It cannot be examined.
    """
    entry = file_entry(path)
    if entry is None:
        raise FileMissingError(f"PDF nicht gefunden: {path.name}", path=path)
    return entry.mtime_ns, entry.size


def _has_stamps_or_unreadable(path: Path) -> bool:
    """Old stamps in ``path``? An unreadable PDF counts as "yes": it stays pending and its write reports the error."""
    try:
        return pdf_has_marker_stamps(path)
    except Exception:
        return True


class PdfMarkStateRepository:
    """Reads and records ``korrektor_pdf_marks.json`` of an exam folder."""

    def load(self, folder: Path) -> dict[str, WrittenMarks]:
        """All entries; a missing or unreadable file (or entry) counts as "nothing written yet"."""
        raw = read_json_or_default(folder / STATE_FILENAME, {}, tolerate={"missing", "unreadable", "invalid"})
        entries: dict[str, WrittenMarks] = {}
        for pdf, item in (raw.get("pdfs") or {}).items() if isinstance(raw, dict) else ():
            try:
                entries[str(pdf)] = WrittenMarks(
                    str(item["fingerprint"]), int(item["mtime_ns"]), int(item["size"]), tuple(str(i) for i in item.get("outside_ids", ()))
                )
            except (KeyError, TypeError, ValueError):
                continue
        return entries

    def record(self, folder: Path, written: Mapping[str, tuple[str, Sequence[str]]]) -> None:
        """Remember ``{pdf: (fingerprint, outside_ids)}`` as just written (stat taken now), keeping the other entries."""
        entries = self.load(folder)
        for pdf, (fingerprint, outside_ids) in written.items():
            mtime_ns, size = _stat(folder / pdf)
            entries[pdf] = WrittenMarks(fingerprint, mtime_ns, size, tuple(outside_ids))
        payload = {
            "pdfs": {
                pdf: {"fingerprint": e.fingerprint, "mtime_ns": e.mtime_ns, "size": e.size, "outside_ids": list(e.outside_ids)}
                for pdf, e in sorted(entries.items())
            }
        }
        atomic_write_json(folder / STATE_FILENAME, payload)

    def pending(self, folder: Path, wanted: Mapping[str, PdfMarks]) -> list[str]:
        """PDFs of ``wanted`` that have to be (re)written, in ``wanted`` order; missing files are skipped.

        Side effect: an unknown PDF without marks and without old stamps is
        recorded as current (see module docstring) - one inspection, never a rewrite.
        """
        entries = self.load(folder)
        pending: list[str] = []
        clean: dict[str, tuple[str, Sequence[str]]] = {}
        for pdf, marks in wanted.items():
            path = folder / pdf
            if not query.is_file(path):
                continue
            entry = entries.get(pdf)
            if entry is not None and entry.fingerprint == marks.fingerprint and (entry.mtime_ns, entry.size) == _stat(path):
                continue
            if entry is None and marks.mark_count == 0 and not _has_stamps_or_unreadable(path):
                clean[pdf] = (marks.fingerprint, ())
                continue
            pending.append(pdf)
        if clean:
            self.record(folder, clean)
        return pending

    def outside_ids(self, folder: Path) -> set[str]:
        """Ids of all marks left out at the last write of each PDF (for "PDFs: … außerhalb")."""
        return {mark_id for entry in self.load(folder).values() for mark_id in entry.outside_ids}
