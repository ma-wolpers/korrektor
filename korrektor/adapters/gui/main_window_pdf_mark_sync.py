"""Keep the working PDFs' burnt-in marks current - only the PDFs whose marks changed are rewritten.

What a PDF should carry is its fingerprint (`pdf_mark_fingerprint.pdf_fingerprints`)
over the marks with their Superposition texts at the current points
(`live_text.with_current_live_texts`); what it carries is recorded after every
write (`PdfMarkStateRepository`, ``korrektor_pdf_marks.json``). "Pending" = the
two differ or the file changed since. Every write goes through
`write_marks_into_pdf` (one write path) and records the marks it left out
(outside their bounds) - the button and the PDF status report them from there.

Two callers, one difference: "PDFs jetzt schreiben", the batch export and the
"spätestens" points write everything at once and *save* the updated texts
(`refresh_live_contents`, the last known value survives a later missing
score); the background writer (`main_window_pdf_mark_background.py`) writes one
PDF at a time and never saves the exam - a save would change ``updated_at``
and turn another open copy's next save into an `ExamConflictError`.

A text in a font this computer does not have would come out in the standard font. No PDF is
written like that unasked (`MissingFontError`); only the button asks and then does it (``stand_in``).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from bw_gui.files import query

from korrektor.core.domain.live_text import with_current_live_texts
from korrektor.core.domain.models import ExamProject, PdfAnnotation
from korrektor.core.domain.pdf_mark_fingerprint import PdfMarks, pdf_fingerprints
from korrektor.infrastructure.pdf.mark_writeback import write_marks_into_pdf
from korrektor.infrastructure.rendering.mark_fonts import missing_text_fonts


class MissingFontError(ValueError):
    """A PDF was not written because one of its texts has a font that is missing on this computer."""


@dataclass(slots=True)
class PdfWriteRound:
    """Outcome of writing the pending PDFs once."""

    written: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    stale_live_marks: list[tuple[PdfAnnotation, str]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PdfMarkStatus:
    """What the PDF status in the correction header shows."""

    pending: int
    failed: int
    outside: int


def pdf_status_text(status: PdfMarkStatus) -> str:
    """Header text for ``status``: "PDFs aktuell", "PDFs: 2 ausstehend, 1 nicht schreibbar · 3 Markierungen außerhalb"."""
    parts = [f"{status.pending} ausstehend"] if status.pending else []
    if status.failed:
        parts.append(f"{status.failed} nicht schreibbar")
    text = "PDFs: " + ", ".join(parts) if parts else "PDFs aktuell"
    if status.outside:
        text += f" · {status.outside} Markierung{'' if status.outside == 1 else 'en'} außerhalb"
    return text


class MainWindowPdfMarkSyncMixin:
    """Finds and writes the pending PDFs of the open exam."""

    def _pdf_folder(self) -> Path:
        """Folder of the open exam (its PDFs and ``korrektor_pdf_marks.json``)."""
        return Path(self._current_exam.folder_path)

    def _pdf_target_exam(self, *, save: bool) -> tuple[ExamProject, list[tuple[PdfAnnotation, str]]]:
        """The open exam with every Superposition at its current text, and the marks whose value is missing.

        ``save=True`` stores changed texts (no undo step) and makes the result
        the open exam; ``save=False`` leaves exam and file untouched and
        returns an in-memory copy (background writer).
        """
        if save:
            self._current_exam, stale = self._controller.refresh_live_contents(exam=self._current_exam)
            return self._current_exam, stale
        scores = self._controller.load_scores_for_exam(exam=self._current_exam)
        annotations, stale = with_current_live_texts(self._current_exam, scores)
        return replace(self._current_exam, pdf_annotations=annotations), stale

    def _pending_pdfs(self, wanted: dict[str, PdfMarks]) -> list[str]:
        """PDFs that have to be rewritten (``PdfMarkStateRepository.pending``)."""
        return self.deps.pdf_mark_state_repository.pending(self._pdf_folder(), wanted)

    def _write_pdf_marks(self, exam: ExamProject, pdf: str, marks: PdfMarks, *, stand_in: bool = False) -> None:
        """Write the marks of ``pdf`` from ``exam`` and record the new state; raises if the write fails (file unchanged).

        ``stand_in``: the user agreed to the standard font where a font is missing; otherwise that
        raises a `MissingFontError`.

        The write is no history step, so it is noted in `OwnRewrites`: an undo
        of the Scan-Werkstatt must not take it for a foreign change.
        """
        annotations = [item for item in exam.pdf_annotations if item.student_pdf == pdf]
        if not stand_in and (fonts := missing_text_fonts(annotations)):
            raise MissingFontError(f"auf diesem Rechner fehlt die Schrift {', '.join(fonts)}")
        self._pdf_documents.invalidate([pdf])  # the preview reads the rewritten file afterwards
        student = next((item for item in exam.students if item.pdf_filename == pdf), None)
        if student is None:
            raise ValueError("gehört zu keiner Person dieser Klausur")
        path = self._pdf_folder() / pdf
        identity = self.deps.own_rewrites.identity(path)
        outside = write_marks_into_pdf(path, student, annotations, self._build_correction_templates(exam))
        self.deps.own_rewrites.note(path, identity)
        self.deps.pdf_mark_state_repository.record(
            self._pdf_folder(), {pdf: (marks.fingerprint, [item.annotation_id for item in outside])}
        )

    def _missing_fonts_of_pending_pdfs(self) -> list[str]:
        """Names of the fonts that are missing here for the PDFs to be written next."""
        exam, _stale = self._pdf_target_exam(save=False)
        pending = set(self._pending_pdfs(pdf_fingerprints(exam)))
        return missing_text_fonts(mark for mark in exam.pdf_annotations if mark.student_pdf in pending)

    def _write_pending_pdfs(self, *, stand_in: bool = False) -> PdfWriteRound:
        """Write every pending PDF now, saving updated texts first; failures are collected, not raised (``stand_in``: `_write_pdf_marks`)."""
        result = PdfWriteRound()
        exam, result.stale_live_marks = self._pdf_target_exam(save=True)
        wanted = pdf_fingerprints(exam)
        missing = [pdf for pdf, marks in wanted.items() if marks.mark_count and not query.is_file(self._pdf_folder() / pdf)]
        result.failures.extend(f"Datei fehlt: {pdf}" for pdf in missing)
        for pdf in self._pending_pdfs(wanted):
            try:
                self._write_pdf_marks(exam, pdf, wanted[pdf], stand_in=stand_in)
            except Exception as exc:
                result.failures.append(f"{pdf}: {exc}")
                continue
            result.written.append(pdf)
        self._pdf_sync_failed = {}
        return result

    def _write_next_pending_pdf(self) -> PdfMarkStatus:
        """Background step: write at most one pending PDF (without saving the exam) and return the status after it.

        A PDF whose write failed is skipped while its fingerprint stays the same
        (``_pdf_sync_failed``) - it is counted as failed instead of being tried
        on every tick; any change to its marks, or "PDFs jetzt schreiben", tries again.
        """
        exam, _stale = self._pdf_target_exam(save=False)
        wanted = pdf_fingerprints(exam)
        pending = self._pending_pdfs(wanted)
        failed = [pdf for pdf in pending if self._pdf_sync_failed.get(pdf, ("",))[0] == wanted[pdf].fingerprint]
        todo = [pdf for pdf in pending if pdf not in failed]
        if todo:
            pdf = todo.pop(0)
            try:
                self._write_pdf_marks(exam, pdf, wanted[pdf])
            except Exception as exc:
                reason = str(exc) if isinstance(exc, MissingFontError) else "in einem anderen Programm geöffnet?"
                self._pdf_sync_failed[pdf] = (wanted[pdf].fingerprint, reason)
                failed.append(pdf)
        return PdfMarkStatus(pending=len(todo), failed=len(failed), outside=len(self._marks_left_out_of_pdfs()))

    def _marks_left_out_of_pdfs(self) -> list[PdfAnnotation]:
        """Marks the last writes left out (outside their bounds) that still exist, in exam order."""
        ids = self.deps.pdf_mark_state_repository.outside_ids(self._pdf_folder())
        return [item for item in self._current_exam.pdf_annotations if item.annotation_id in ids]
