from __future__ import annotations

from app.adapters.gui.dialog_services import messagebox
from app.adapters.gui.main_window_pdf_mark_sync import PdfMarkStatus, pdf_status_text
from app.core.domain.mark_labels import mark_label, mark_location_line
from app.core.domain.models import PdfAnnotation


class MainWindowCorrectionMarkersExportMixin:
    """"PDFs jetzt schreiben": bring every working PDF's burnt-in marks up to date now, then report.

    Writing itself (which PDFs are pending, the one write path, the recorded
    state) lives in `MainWindowPdfMarkSyncMixin` (`main_window_pdf_mark_sync.py`);
    only PDFs whose marks changed since their last write are rewritten. The
    stamps are the preview's images (``mark_stamps``); marks outside their
    bounds are not burnt in - afterwards one question names each of them (person,
    page, sub-task, symbol - `mark_labels.mark_location_line`, taken from the
    recorded state, so also those of PDFs that needed no rewrite) and offers to
    delete them in one undo step.

    Punkte-/Prozent-/Noten-Superpositionen are brought to the current points
    first (`refresh_live_contents`, after saving the points field still being
    typed in); one whose value is missing now keeps its last text and is named
    afterwards (`_report_stale_live_marks`).
    """

    _OUTSIDE_PREVIEW_LINES = 12

    def _save_correction_annotations_to_pdfs(self) -> None:
        """Button "PDFs jetzt schreiben" (see `_write_pdfs_now`)."""
        self._write_pdfs_now()

    def _write_pdfs_now(self) -> bool:
        """Write all pending PDFs now; show failures, missing values and marks left out.

        Shared by the button and the batch export (which stops when this
        returns False). The background writer pauses meanwhile
        (``_pdf_sync_foreground``): Tk keeps running timers while a dialog is open.

        Returns:
            True when every PDF is current, False after a failure (already shown).
        """
        if self._current_exam is None or self._controller is None:
            return False
        self._pdf_sync_foreground = True
        try:
            return self._write_pdfs_now_unguarded()
        finally:
            self._pdf_sync_foreground = False

    def _write_pdfs_now_unguarded(self) -> bool:
        self._save_current_correction_score()
        self._save_current_correction_comment()
        result = self._write_pending_pdfs()
        if result.failures:
            messagebox.showerror("PDF-Speichern fehlgeschlagen", "\n".join(result.failures))
            return False
        self._apply_detail_labels(self._current_exam)
        if self._correction_mode_active:
            self._render_correction_preview()
        count = len(result.written)
        self._status_var.set(
            f"{count} PDF{'s' if count != 1 else ''} mit den aktuellen Markierungen geschrieben" if count else "Alle PDFs sind aktuell"
        )
        if result.stale_live_marks:
            self._report_stale_live_marks(result.stale_live_marks)
        left_out = self._marks_left_out_of_pdfs()
        if left_out:
            self._offer_to_delete_outside_marks(left_out)
        self._pdf_status_var.set(pdf_status_text(PdfMarkStatus(0, 0, len(self._marks_left_out_of_pdfs()))))
        return True

    def _report_stale_live_marks(self, stale: list[tuple[PdfAnnotation, str]]) -> None:
        """Name every Superposition mark that kept its last text because its value is missing now, and why."""
        names = {student.pdf_filename: student.display_name for student in self._current_exam.students}
        lines = [
            f"• {names.get(item.student_pdf, item.student_pdf)}, S. {item.page_number}: {mark_label(item)} – {problem}"
            for item, problem in stale
        ]
        shown = lines[: self._OUTSIDE_PREVIEW_LINES]
        if len(lines) > len(shown):
            shown.append(f"… und {len(lines) - len(shown)} weitere")
        messagebox.showwarning(
            "Exporthinweis",
            "Diese eingefügten Werte ließen sich nicht neu berechnen und stehen mit dem zuletzt bekannten Wert in der PDF:\n\n"
            + "\n".join(shown),
        )

    def _offer_to_delete_outside_marks(self, annotations: list[PdfAnnotation]) -> None:
        """Name every mark that was not burnt in (person, page, sub-task, symbol) and ask to delete them.

        "Ja" deletes exactly these marks in one undo step (`delete_annotations_immediate`);
        "Nein" keeps them - they stay in the exam and in the preview, just not in the PDF.
        """
        names = {student.pdf_filename: student.display_name for student in self._current_exam.students}
        lines = [f"• {mark_location_line(item, names.get(item.student_pdf, item.student_pdf))}" for item in annotations]
        shown = lines[: self._OUTSIDE_PREVIEW_LINES]
        if len(lines) > len(shown):
            shown.append(f"… und {len(lines) - len(shown)} weitere")
        count = len(annotations)
        subject = "Diese Markierung liegt" if count == 1 else f"Diese {count} Markierungen liegen"
        question = "Markierung löschen?" if count == 1 else f"Alle {count} löschen?"
        if not messagebox.askyesno(
            "Exporthinweis",
            f"{subject} außerhalb ihres Bereichs und wurde{'' if count == 1 else 'n'} nicht in die PDF übernommen:\n\n"
            + "\n".join(shown)
            + f"\n\n{question} (Rückgängig mit Strg+Z)",
        ):
            return
        updated = self._controller.delete_annotations_immediate(
            exam=self._current_exam, annotation_ids=[item.annotation_id for item in annotations]
        )
        if updated is None:
            return
        self._current_exam = updated
        if self._correction_mode_active:
            self._render_correction_preview()
        self._status_var.set("Original-PDF überschrieben, Markierungen außerhalb gelöscht")
