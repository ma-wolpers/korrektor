"""Keep the working PDFs' burnt-in marks current - only the PDFs whose marks changed are rewritten.

What a PDF should carry is its fingerprint (`pdf_mark_fingerprint.pdf_fingerprints`,
after `refresh_live_contents` brought Superposition texts to the current points);
what it carries is recorded after every write (`PdfMarkStateRepository`,
``korrektor_pdf_marks.json``). "Pending" = the two differ or the file changed since.
Every write goes through `write_marks_into_pdf` (one write path) and records
the marks it left out (outside their bounds) - the button reports them from there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.core.domain.models import PdfAnnotation
from app.core.domain.pdf_mark_fingerprint import PdfMarks, pdf_fingerprints
from app.infrastructure.pdf.mark_writeback import write_marks_into_pdf


@dataclass(slots=True)
class PdfWriteRound:
    """Outcome of writing the pending PDFs once."""

    written: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    stale_live_marks: list[tuple[PdfAnnotation, str]] = field(default_factory=list)


class MainWindowPdfMarkSyncMixin:
    """Finds and writes the pending PDFs of the open exam."""

    def _pdf_folder(self) -> Path:
        """Folder of the open exam (its PDFs and ``korrektor_pdf_marks.json``)."""
        return Path(self._current_exam.folder_path)

    def _wanted_pdf_marks(self) -> tuple[dict[str, PdfMarks], list[tuple[PdfAnnotation, str]]]:
        """Fingerprints of the open exam after bringing Superposition texts up to date (saved without undo)."""
        self._current_exam, stale = self._controller.refresh_live_contents(exam=self._current_exam)
        return pdf_fingerprints(self._current_exam), stale

    def _pending_pdfs(self, wanted: dict[str, PdfMarks]) -> list[str]:
        """PDFs that have to be rewritten (``PdfMarkStateRepository.pending``)."""
        return self.deps.pdf_mark_state_repository.pending(self._pdf_folder(), wanted)

    def _write_pdf_marks(self, pdf: str, marks: PdfMarks) -> None:
        """Write the marks of ``pdf`` and record the new state; raises if the write fails (file unchanged)."""
        cached = self._doc_cache.pop(pdf, None)  # the preview's open handle would block the replace on Windows
        if cached is not None:
            try:
                cached.close()
            except Exception:
                pass
        annotations = [item for item in self._current_exam.pdf_annotations if item.student_pdf == pdf]
        templates = self._build_correction_templates(self._current_exam)
        outside = write_marks_into_pdf(self._pdf_folder() / pdf, annotations, templates)
        self.deps.pdf_mark_state_repository.record(
            self._pdf_folder(), {pdf: (marks.fingerprint, [item.annotation_id for item in outside])}
        )

    def _write_pending_pdfs(self) -> PdfWriteRound:
        """Write every pending PDF now (button, batch export, leaving the exam); failures are collected, not raised."""
        result = PdfWriteRound()
        wanted, result.stale_live_marks = self._wanted_pdf_marks()
        missing = [pdf for pdf, marks in wanted.items() if marks.mark_count and not (self._pdf_folder() / pdf).is_file()]
        result.failures.extend(f"Datei fehlt: {pdf}" for pdf in missing)
        for pdf in self._pending_pdfs(wanted):
            try:
                self._write_pdf_marks(pdf, wanted[pdf])
            except Exception as exc:
                result.failures.append(f"{pdf}: {exc}")
                continue
            result.written.append(pdf)
        return result

    def _marks_left_out_of_pdfs(self) -> list[PdfAnnotation]:
        """Marks the last writes left out (outside their bounds) that still exist, in exam order."""
        ids = self.deps.pdf_mark_state_repository.outside_ids(self._pdf_folder())
        return [item for item in self._current_exam.pdf_annotations if item.annotation_id in ids]
