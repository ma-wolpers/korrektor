"""Menü "Klausur": Abgaben nachtragen (Ordnerabgleich, Sammel-PDF) und leere Abgaben löschen.

The window side only asks; `UiIntentControllerSubmissionsMixin` changes and
records the undo step. Deleting is limited to unbewertete submissions (user
rule) - evaluated ones are listed with the reason but cannot be ticked - and
always ends with an extra warning, because the PDF files are deleted for good.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from app.adapters.gui.dialog_services import messagebox
from app.adapters.gui.import_split_session import SplitExamFolder
from app.core.domain.models import ExamProject

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.dialogs import ScrollablePopupWindow  # noqa: E402
from bw_gui.runtime import ui, widgets  # noqa: E402
from bw_gui.widgets import CheckList  # noqa: E402

_PENDING_EDITS_TEXT = "Bitte zuerst die offenen Änderungen der Scan-Werkstatt übernehmen oder verwerfen."


class MainWindowSubmissionsMixin:
    """Change the person list of the open (or selected) exam afterwards."""

    def _submission_exam(self, title: str) -> ExamProject | None:
        """The exam to change, or ``None`` (no controller, pending Scan-Werkstatt edits, nothing chosen)."""
        if self._controller is None:
            return None
        session = self._scan_session
        if session is not None and session.changed_pdfs():
            messagebox.showinfo(title, _PENDING_EDITS_TEXT)
            return None
        return self._exam_for_menu_action()

    def _menu_add_submissions_from_folder(self) -> None:
        """"Neue Abgaben aus dem Ordner übernehmen…": list the new PDFs (and conflicts), confirm, add."""
        title = "Neue Abgaben übernehmen"
        exam = self._submission_exam(title)
        if exam is None:
            return
        try:
            plan = self.deps.add_submissions_usecase.pending(exam)
        except Exception as exc:
            messagebox.showerror(title, f"Klausurordner konnte nicht gelesen werden: {exc}")
            return
        if plan.conflicts:
            messagebox.showerror(
                title,
                "Diese PDFs lassen sich nicht eindeutig zuordnen, deshalb wurde nichts übernommen:\n\n"
                + "\n".join(plan.conflicts)
                + "\n\nBitte die Dateien umbenennen.",
            )
            return
        if not plan.new_students:
            self.set_status("Keine neuen Abgaben im Klausurordner")
            return
        names = "\n".join(f"• {student.pdf_filename}" for student in plan.new_students)
        if messagebox.askyesno(title, f"{len(plan.new_students)} neue Abgabe(n) in die Klausur übernehmen?\n\n{names}"):
            self._controller.add_submissions_immediate(exam=exam)

    def _menu_split_into_exam(self) -> None:
        """"Sammel-PDF in diese Klausur aufteilen…": the import wizard writes straight into the exam folder."""
        exam = self._submission_exam("Sammel-PDF aufteilen")
        if exam is None:
            return

        def added(folders: Sequence[SplitExamFolder]) -> None:
            names = {name: shown for folder in folders for name, shown in folder.display_name_by_filename.items()}
            self._controller.add_submissions_immediate(exam=exam, display_names=names)

        if not self.open_import_split_wizard(on_split_complete=added, target_folder=Path(exam.folder_path)):
            self.set_status("PDF-Import nicht gestartet")

    def _menu_delete_submissions(self) -> None:
        """"Leere Abgaben löschen…": tick unbewertete submissions, then confirm the final deletion."""
        title = "Leere Abgaben löschen"
        exam = self._submission_exam(title)
        if exam is None:
            return
        traces = self.deps.delete_submissions_usecase.traces(exam)
        deletable = [s for s in exam.students if not traces[s.student_id]]
        if not deletable:
            messagebox.showinfo(title, "Alle Abgaben sind schon bewertet - gelöscht werden können nur unbewertete.")
            return
        popup = ScrollablePopupWindow(self.root, title=title, geometry="520x600", minsize=(400, 300), theme_key=self._tooltip_theme_key)
        body = widgets.Frame(popup.content, padding=10)
        body.pack(fill=ui.BOTH, expand=True)
        widgets.Label(body, text="Welche Abgaben sollen samt PDF-Datei gelöscht werden?").pack(anchor=ui.W)
        picker = CheckList(body, groups=[("", [(s.student_id, s.display_name) for s in deletable])])
        picker.pack(fill=ui.X, pady=(8, 0))
        evaluated = [f"{s.display_name}: {', '.join(traces[s.student_id])}" for s in exam.students if traces[s.student_id]]
        if evaluated:
            widgets.Label(body, text="Bewertet, deshalb nicht löschbar:\n" + "\n".join(evaluated), style="Muted.TLabel",
                          justify=ui.LEFT, wraplength=470).pack(anchor=ui.W, pady=(12, 0))

        def delete() -> None:
            chosen = picker.selected_values()
            if not chosen:
                self.set_status("Keine Abgabe ausgewählt")
                return
            if self._confirm_submission_delete(exam, chosen, parent=popup):
                popup._request_close()
                self._controller.delete_submissions_immediate(exam=exam, student_ids=chosen)

        buttons = widgets.Frame(body)
        buttons.pack(fill=ui.X, pady=(14, 0))
        widgets.Button(buttons, text="Abbrechen", style="SecondaryAction.TButton", command=popup._request_close).pack(side=ui.RIGHT)
        widgets.Button(buttons, text="Löschen…", style="SecondaryAction.TButton", command=delete).pack(side=ui.RIGHT, padx=(0, 8))

    @staticmethod
    def _confirm_submission_delete(exam: ExamProject, student_ids: Sequence[str], *, parent) -> bool:
        """The extra warning: name every person and file; the default answer is "Nein"."""
        chosen = [s for s in exam.students if s.student_id in set(student_ids)]
        lines = "\n".join(f"• {s.display_name} ({s.pdf_filename})" for s in chosen)
        return messagebox.askyesno(
            "Endgültig löschen?",
            f"{len(chosen)} Abgabe(n) und ihre PDF-Dateien werden endgültig gelöscht:\n\n{lines}\n\n"
            "Rückgängig geht nur mit Strg+Z, solange Korrektor offen ist. Wirklich löschen?",
            icon="warning",
            default="no",
            parent=parent,
        )
