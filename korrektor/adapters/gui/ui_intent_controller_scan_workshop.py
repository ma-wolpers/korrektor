from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from bw_gui.files import delete_file

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.scan_workshop_state import PdfEditState, real_pages
from korrektor.adapters.gui.ui_intent_controller_pdf_replacement import replacement_temp_path
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.page_remap import PdfPagePlan, RemapResult, remap_exam
from korrektor.core.domain.submission_roster import adopt_page_counts
from korrektor.infrastructure.pdf.page_counts import PageCountMismatch, page_count_mismatches
from korrektor.infrastructure.pdf.page_editing import PageEdit, source_transform, write_edited_pdf
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.pdf.pdf_replacement import ScanWorkshopApplyError
from korrektor.infrastructure.pdf.pdf_sources import close_quietly


class UiIntentControllerScanWorkshopMixin:
    """Scan-Werkstatt "Änderungen übernehmen": one transaction over PDFs and exam data, fully undoable.

    Order (binding): plan the re-mapped exam in memory -> write every edited
    PDF to its temp file (nothing existing touched yet) -> swap, save and
    undo step through the shared `_swap_pdfs_and_save`.
    """

    def plan_scan_workshop_apply(self, *, exam: ExamProject, states: dict[str, PdfEditState]) -> RemapResult:
        """Re-map all page-bound data for the changed PDFs (pure; nothing is written).

        ``states`` count the PDF's own pages, `remap_exam` places of the exam:
        ``student.pages()`` lists the place of every PDF page.

        Raises:
            ValueError: A PDF got another number of pages since the Werkstatt was
                opened (unknown pages would be left out), or `remap_exam` refuses.
        """
        folder = Path(exam.folder_path)
        if mismatches := page_count_mismatches(folder, [student for student in exam.students if student.pdf_filename in states]):
            raise ValueError("\n".join(item.text() for item in mismatches) + "\nBitte die Scan-Werkstatt verlassen und neu öffnen.")
        places = {student.pdf_filename: student.pages() for student in exam.students}
        handed_over = _handed_over(folder, states)
        plans: dict[str, PdfPagePlan] = {}
        for pdf, state in states.items():
            source = open_pdf(folder / pdf)
            place_of = dict(enumerate(places[pdf], start=1))
            gone = handed_over.get(pdf, {})
            try:
                transforms = {
                    place_of[page]: source_transform(source, page, gone[page][2] if page in gone else state.edit_for(page))
                    for page in range(1, state.page_count + 1)
                }
            finally:
                close_quietly(source)
            plans[pdf] = PdfPagePlan(
                mapping={place_of[page]: new for page, new in state.page_mapping().items()},
                transforms=transforms,
                new_page_count=len(real_pages(state.kept_order())),
                missing_pages=state.missing_places(),
                added_places=state.added_places(),
                handed_over={place_of[page]: (to, place) for page, (to, place, _edit) in gone.items()},
            )
        return remap_exam(exam, plans)

    def scan_page_mismatches(self, *, exam: ExamProject) -> list[PageCountMismatch]:
        """Persons of ``exam`` whose PDF has another number of pages than the exam data say."""
        return page_count_mismatches(Path(exam.folder_path), exam.students)

    def adopt_page_counts_immediate(self, *, exam: ExamProject, mismatches: Sequence[PageCountMismatch]) -> ExamProject | None:
        """Take the page numbers of the PDFs over into the exam (`adopt_page_counts`), one undo step; ``None`` = not saved (reported)."""
        before_payload = exam.to_dict()
        changed = ExamProject.from_dict(before_payload)
        adopt_page_counts(changed, {item.student.student_id: item.actual for item in mismatches if item.actual is not None})
        exam_file = self._save_exam_guarded(changed)
        if exam_file is None:
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        after_payload = updated.to_dict()
        description = f"Seitenzahl aus {len(mismatches)} PDF(s) übernommen"
        self._record_history_action(
            description=description,
            undo=lambda: self._write_exam_payload(exam_file, before_payload),
            redo=lambda: self._write_exam_payload(exam_file, after_payload),
            scan_exam_id=updated.exam_id,
        )
        self.refresh_exam_overview()
        self._app.set_status(description)
        return updated

    def apply_scan_workshop_immediate(
        self, *, exam: ExamProject, states: dict[str, PdfEditState], remap: RemapResult
    ) -> ExamProject | None:
        """Write and swap in the edited PDFs (real pages only, gaps live in the exam data), save the re-mapped exam, record the undo step."""
        folder = Path(exam.folder_path)
        temp_by_target: dict[Path, Path] = {}
        try:
            for pdf, state in states.items():
                target = folder / pdf
                temp = replacement_temp_path(target)
                write_edited_pdf(target, real_pages(state.order), state.edits, temp, state.added)
                temp_by_target[target] = temp
        except Exception as exc:
            for temp in temp_by_target.values():
                delete_file(temp, missing_ok=True)
            messagebox.showerror("Scan-Werkstatt", f"Die bearbeiteten PDFs konnten nicht erzeugt werden:\n{exc}\n\nEs wurde nichts verändert.")
            return None

        try:
            updated, backup = self._swap_pdfs_and_save(
                before_payload=exam.to_dict(), exam=remap.exam, temp_by_target=temp_by_target,
                description=f"Scan-Werkstatt: {len(states)} PDF(s) geändert", from_scan_workshop=True,
            )
        except ScanWorkshopApplyError as exc:
            rest = ("\n\nDiese Dateien bitte prüfen:\n" + "\n".join(str(path) for path in exc.leftover_files)) if exc.leftover_files else "\n\nEs wurde nichts verändert."
            messagebox.showerror("Scan-Werkstatt", f"Übernehmen fehlgeschlagen:\n{exc.cause}{rest}")
            return None
        self._app.set_status(f"Scan-Werkstatt: {len(states)} PDF(s) geändert, Originale in {backup}")
        return updated


def _handed_over(folder: Path, states: dict[str, PdfEditState]) -> dict[str, dict[int, tuple[str, int, PageEdit]]]:
    """``{PDF: {its page: (PDF it goes to, new place there, edit there)}}`` of all pages that change the person.

    Such a page lies in another person's present PDF; a page from a backup lies in the backup folder.
    """
    result: dict[str, dict[int, tuple[str, int, PageEdit]]] = {}
    for target, state in states.items():
        for place, page in enumerate(state.kept_order(), start=1):
            source = state.added.get(page)
            if source is not None and source.path.parent == folder and source.path.name in states:
                result.setdefault(source.path.name, {})[source.page_number] = (target, place, state.edit_for(page))
    return result
