from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import fitz
from bw_gui.files import BatchItem, BroadExpectedError, query

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.export_feedback import (
    batch_rejection_text,
    failed_item_texts,
    warn_if_not_opened,
    written_owners,
)
from korrektor.core.domain.models import ExamProject, StudentExam
from korrektor.infrastructure.pdf.pdf_document_writer import (
    drop_trailing_page,
    flatten_annotations,
    read_trailing_page_marker,
    stamp_marked_stats_page,
    write_pdf_copy_atomically,
)
from korrektor.infrastructure.export_service import export_batch_through_service
from korrektor.infrastructure.repositories.file_utils import render_filename_template, sanitize_filename_stem
from korrektor.infrastructure.rendering.competency_chart_renderer import figure_to_pdf_bytes
from korrektor.infrastructure.rendering.student_result_report_renderer import render_student_result_report


class _BatchItemProblem(Exception):
    """This person's export copy cannot be made (inconsistent Statistikseite, no evaluation); the text is user-facing."""


_PDF_CONTENT_ERROR = BroadExpectedError(
    RuntimeError, "PyMuPDF meldet kaputte oder nicht verarbeitbare PDFs als RuntimeError (FileDataError u. a.)"
)
"""Declared so a broken working PDF fails only that person, as before the switch to the export service."""


@dataclass(slots=True)
class _BatchExportTarget:
    """One resolved, still-unwritten export destination for a single student."""

    student: StudentExam
    source_path: Path
    destination_path: Path


class UiIntentControllerBatchExportMixin:
    """Zentraler Exportmodus: alle ausgewaehlten Schueler:innen-PDFs in einem Rutsch exportieren.

    Rein lesend gegenueber Exam und Arbeits-PDFs (kein Exam-Mutator, keine
    `HistoryAction` - Muster `export_student_results`): die Klausur-JSON
    und jede Arbeits-PDF (`exam.folder_path / student.pdf_filename`)
    bleiben unangetastet, es entstehen ausschliesslich neue Dateien unter
    dem gewaehlten Zielordner. Quelle ist immer der zuletzt gespeicherte
    Stand der Arbeits-PDF - kein automatisches "Alle PDFs ueberschreiben".

    Jede Kopie wird zum Schluss geflattet (`flatten_annotations`):
    Markierungen und sonstige Kommentare sind dort fester Seiteninhalt und
    sehen in jedem PDF-Programm gleich aus. Die Arbeits-PDF behaelt ihre
    Annotationen, damit "Alle PDFs ueberschreiben" sie ersetzen kann.

    Ablauf in zwei Phasen: zuerst ein vollstaendiger, alles-oder-nichts-
    Preflight ueber die **gesamte** Auswahl - hier unbekannte Person,
    fehlende Arbeits-PDF, nicht sanitisierbarer Ordner-/Dateiname, Ziel ist
    eine Arbeits-PDF der Klausur; im Export-Dienst
    (`export_batch_through_service`) Ziel existiert schon und zwei Personen
    mit demselben Dateinamen (unter Windows ohne Gross-/Kleinschreibung).
    Schlaegt irgendeine Pruefung fehl, wird **nichts** geschrieben und die
    Methode gibt `None` zurueck (Diagnose bereits per `messagebox` gezeigt).
    Erst danach beginnt das eigentliche Schreiben, je Datei atomar ueber den
    Dienst; ab hier ist ein Fehlschlag bei einer einzelnen Person kein Grund,
    die uebrigen nicht zu exportieren (`(exported, failed)`,
    Rueckgabekonvention von `export_student_results`). Ist „PDFs nach dem
    Export automatisch oeffnen“ an, oeffnet der Dienst danach den Zielordner.

    Leere `sections` sind erlaubt: Dann wird keine Statistikseite
    angehaengt, eine vorhandene (per Markierung bestaetigte) faellt in der
    Kopie weg, und die Auswertung wird gar nicht erst berechnet - der
    Export dient dann nur dem Kopieren und Umbenennen. Die Konsistenzpruefung
    Markierung vs. `stats_report_appended` gilt trotzdem, weil sie
    entscheidet, ob die letzte Seite geloescht werden darf.
    """

    def export_students_batch(
        self,
        *,
        exam: ExamProject,
        student_ids: Sequence[str],
        scores: dict[str, dict[str, float]],
        sections: frozenset[str],
        chart_type: str,
        chart_scope: str,
        output_dir: Path,
        per_student_folders: bool,
        filename_template: str,
    ) -> tuple[list[str], list[str]] | None:
        target_ids = list(dict.fromkeys(student_ids))
        if not target_ids:
            messagebox.showerror("Ungültige Eingabe", "Keine Personen ausgewählt.")
            return None

        targets = self._resolve_batch_export_targets_or_none(
            exam=exam,
            target_ids=target_ids,
            output_dir=output_dir,
            per_student_folders=per_student_folders,
            filename_template=filename_template,
        )
        if targets is None:
            return None
        working_pdf_diagnostic = self._check_batch_export_spares_working_pdfs_or_none(exam, targets)
        if working_pdf_diagnostic is not None:
            messagebox.showerror("Export nicht möglich", working_pdf_diagnostic)
            return None

        if not self._class_notes_fit(exam=exam, student_ids=target_ids, scores=scores, sections=sections):
            return None

        items = [
            BatchItem(
                target.destination_path.relative_to(output_dir).as_posix(),
                self._batch_export_writer(
                    exam=exam, target=target, scores=scores, sections=sections, chart_type=chart_type, chart_scope=chart_scope
                ),
            )
            for target in targets
        ]
        result = export_batch_through_service(
            "pdf", output_dir, items, expected_errors=(_BatchItemProblem, _PDF_CONTENT_ERROR)
        )
        owners = [(target.destination_path, target.student.display_name) for target in targets]
        rejection = batch_rejection_text(result, owners)
        if rejection is not None:
            messagebox.showerror("Export nicht möglich", rejection)
            return None
        warn_if_not_opened(result)
        owner_by_target = dict(owners)  # unique now: duplicates were rejected above
        return written_owners(result, owner_by_target), failed_item_texts(result, owner_by_target)

    def _batch_export_writer(
        self,
        *,
        exam: ExamProject,
        target: _BatchExportTarget,
        scores: dict[str, dict[str, float]],
        sections: frozenset[str],
        chart_type: str,
        chart_scope: str,
    ) -> Callable[[Path], None]:
        """The writer of one person's export copy: checks, evaluation, Statistikseite, flatten, write.

        Runs only when the service writes this item (after the preflight), so
        nothing is computed for a batch that is rejected. A problem of this
        person raises `_BatchItemProblem` with a user-facing text; the service
        lists it as this person's failure and goes on with the others.
        """
        student = target.student

        def write(temp: Path) -> None:
            has_existing_marker = read_trailing_page_marker(target.source_path) is not None
            if student.stats_report_appended and not has_existing_marker:
                raise _BatchItemProblem(
                    "laut Klausurdaten ist eine Statistikseite angehängt, die letzte PDF-Seite trägt aber keine "
                    "Korrektor-Markierung - die Datei wurde vermutlich extern verändert."
                )
            if not student.stats_report_appended and has_existing_marker:
                raise _BatchItemProblem(
                    "die letzte PDF-Seite trägt bereits eine Korrektor-Statistikseiten-Markierung, laut Klausurdaten "
                    "ist aber keine angehängt - widersprüchlicher Zustand."
                )

            prepare: Callable[[fitz.Document], None] | None
            if sections:
                result = self.compute_student_result_for_exam(exam=exam, student_id=student.student_id, scores=scores)
                if result is None:
                    raise _BatchItemProblem("Auswertung nicht verfügbar.")
                report_bytes = figure_to_pdf_bytes(
                    render_student_result_report(result, chart_type=chart_type, chart_scope=chart_scope, sections=sections)
                )

                def prepare(document: fitz.Document) -> None:
                    stamp_marked_stats_page(document, report_bytes, replace_existing=has_existing_marker)

            else:
                # Ohne Baustein: nur kopieren/umbenennen, eine vorhandene Statistikseite faellt weg.
                prepare = drop_trailing_page if has_existing_marker else None

            def mutate(document: fitz.Document) -> None:
                if prepare is not None:
                    prepare(document)
                flatten_annotations(document)

            write_pdf_copy_atomically(target.source_path, temp, mutate=mutate)

        return write

    @staticmethod
    def _resolve_batch_export_targets_or_none(
        *,
        exam: ExamProject,
        target_ids: list[str],
        output_dir: Path,
        per_student_folders: bool,
        filename_template: str,
    ) -> list[_BatchExportTarget] | None:
        """Resolve every selected id to a concrete, still-unwritten destination path, or reject the whole batch.

        `index` (fed into `render_filename_template`'s `{Nr}`) is the
        person's stable position in `exam.students` - built once from the
        full roster, not from `target_ids` - so the same person keeps the
        same number regardless of which subset is currently selected for
        export.
        """
        students_by_id = {student.student_id: student for student in exam.students}
        index_by_student_id = {student.student_id: position for position, student in enumerate(exam.students, start=1)}

        targets: list[_BatchExportTarget] = []
        for student_id in target_ids:
            student = students_by_id.get(student_id)
            if student is None:
                messagebox.showerror("Export nicht möglich", f"Unbekannte Person-ID: {student_id}")
                return None

            source_path = Path(exam.folder_path) / student.pdf_filename
            if not query.exists(source_path):
                messagebox.showerror("Export nicht möglich", f"Datei fehlt: {student.pdf_filename}")
                return None

            destination_dir = output_dir
            if per_student_folders:
                folder_name = sanitize_filename_stem(student.display_name, replace_spaces_with=None)
                if folder_name is None:
                    messagebox.showerror(
                        "Export nicht möglich", f"{student.display_name}: kein gültiger Ordnername ableitbar."
                    )
                    return None
                destination_dir = output_dir / folder_name

            stem = render_filename_template(
                filename_template,
                display_name=student.display_name,
                school_class=exam.class_label,
                subject=exam.subject_label,
                index=index_by_student_id[student.student_id],
            )
            if stem is None:
                messagebox.showerror(
                    "Export nicht möglich", f"{student.display_name}: kein gültiger Dateiname aus dem Namensschema ableitbar."
                )
                return None

            targets.append(
                _BatchExportTarget(student=student, source_path=source_path, destination_path=destination_dir / f"{stem}.pdf")
            )
        return targets

    @staticmethod
    def _check_batch_export_spares_working_pdfs_or_none(
        exam: ExamProject, targets: list[_BatchExportTarget]
    ) -> str | None:
        """Return a diagnostic if a destination is any working PDF of this exam, else `None`.

        Covers the whole roster, not only the selected people. `samefile`
        compares the files themselves, so differing upper/lower case, a
        mapped drive or a link cannot hide a match. A destination that does
        not exist yet cannot be a working PDF.
        """
        working_pdfs = [Path(exam.folder_path) / student.pdf_filename for student in exam.students]
        existing_pdfs = [path for path in working_pdfs if query.exists(path)]
        hits = [
            str(target.destination_path)
            for target in targets
            if query.exists(target.destination_path)
            and any(query.same_file(target.destination_path, path) for path in existing_pdfs)
        ]
        if hits:
            return "Der Export darf keine Klausur-PDF überschreiben: " + ", ".join(hits)
        return None
