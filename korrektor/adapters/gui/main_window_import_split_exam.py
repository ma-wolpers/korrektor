"""PDF import wizard with an existing exam as target ("Sammel-PDF in diese Klausur aufteilen…").

Names of persons who are already in the exam mean Nachscans: their pages go
to the end of that person's PDF. All other names become new submissions. The
rules live in `core/domain/exam_import_plan`, writing in the controller
(`import_split_into_exam_immediate`); this mixin asks once, then opens the
Scan-Werkstatt on the first new page, because new pages have to be sorted.
"""

from __future__ import annotations

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.import_split_texts import SINGLE_EXAM_ONLY_TEXT, exam_import_question
from korrektor.core.domain.exam_import_plan import ExamImportPlan, plan_exam_import
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.pdf_split_groups import GroupedSplitPlan


class MainWindowImportSplitExamMixin:
    """Ask, write and hand over a split into the exam in ``ImportSplitSession.target_exam``."""

    def _run_import_split_into_exam(self, plan: GroupedSplitPlan) -> None:
        """Split into the target exam: check, one question with everything that happens, write, open the Scan-Werkstatt.

        The exam is loaded fresh, because the wizard does not block the main
        window - the exam may have changed since it was opened. Any refusal
        or error leaves the wizard open and unchanged.
        """
        session = self._import_split_session
        view = self._import_split_view
        title = "In die Klausur aufteilen"
        if len(plan.written_groups) > 1:
            self._report_import_split_error("Nur eine Klausur möglich", SINGLE_EXAM_ONLY_TEXT)
            return
        if self._scan_edits_pending(title, parent=view.popup):
            return
        repo = self.deps.exam_repository
        try:
            exam = repo.load_exam(repo.exam_file_for(session.target_exam))
        except Exception as exc:
            self._report_import_split_error(title, f"Die Klausur konnte nicht geladen werden:\n{exc}")
            return
        import_plan = plan_exam_import(exam, plan.files)
        if import_plan.problems:
            self._report_import_split_error(title, "Nichts wurde übernommen:\n\n" + "\n".join(f"• {line}" for line in import_plan.problems))
            return
        if not messagebox.askyesno(title, exam_import_question(exam.exam_name, import_plan, plan), parent=view.popup):
            self._jump_to_import_split_section(plan.discarded_sections)
            return
        updated = self._write_import_split(lambda: self._controller.import_split_into_exam_immediate(exam=exam, document=session.document, plan=import_plan))
        if updated is None:
            return
        self._end_import_split_session()
        self._show_imported_pages(updated, import_plan)

    def _show_imported_pages(self, exam: ExamProject, plan: ExamImportPlan) -> None:
        """Open ``exam`` in the Scan-Werkstatt on the first new page (first Nachscan, else first new submission).

        If another exam was opened while the wizard was running, that one
        stays open - switching would drop its open drafts; the status line
        already names what was added.
        """
        if self._current_exam is not None and self._current_exam.exam_id != exam.exam_id:
            return
        status = self._status_var.get()
        self.open_exam_detail(exam, self.deps.exam_repository.exam_file_for(exam))
        self._start_scan_workshop()
        if plan.appends:
            first = plan.appends[0].student  # page count from before the import
            self._scan_session.show(first.pdf_filename, first.pdf_page_count + 1)
        else:
            self._scan_session.show(plan.new_files[0].filename, 1)
        self._render_scan_workshop()
        self._status_var.set(status)
