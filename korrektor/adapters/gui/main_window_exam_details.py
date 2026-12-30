"""Menü "Klausur" → "Klausurdaten bearbeiten…": details and folder of an exam in one form."""

from __future__ import annotations

from pathlib import Path

from korrektor.adapters.gui.catalog_link_reader import CatalogLinkReader
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.exam_details_form import ask_exam_details_with_folder
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.core.domain.models import ExamProject


class MainWindowExamDetailsMixin:
    """Entered exam data stays changeable (user rule): edit it from the detail view or the overview selection."""

    def _exam_for_menu_action(self) -> ExamProject | None:
        """The open exam, else the one selected in the overview (loaded); ``None`` after telling the user why."""
        if self._current_exam is not None:
            return self._current_exam
        selected = self.get_selected_row()
        if selected is None:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Klausur auswählen.")
            return None
        try:
            return self.deps.load_exam_usecase.execute(exam_file=selected.source_file)
        except Exception as exc:
            messagebox.showerror("Fehler", f"Klausur konnte nicht geladen werden: {exc}")
            return None

    def _menu_reload_blattwerk(self) -> None:
        """Menü "Klausur" → "Aus Blattwerk neu einlesen": re-read the linked `.kbw`, confirm the changes, save (undoable)."""
        if self._controller is None:
            return
        exam = self._exam_for_menu_action()
        if exam is None:
            return
        if self._controller.reload_blattwerk_immediate(exam=exam) is not None:
            self.refresh_exam_content_in_place()

    def _menu_edit_exam_details(self) -> None:
        """Ask the exam's details and folder name together, then save (and rename the folder) as one undo step.

        Refused while the Scan-Werkstatt has pending edits: a folder rename
        reopens the exam and would drop them.
        """
        if self._controller is None:
            return
        if self._scan_edits_pending("Klausurdaten bearbeiten"):
            return
        exam = self._exam_for_menu_action()
        if exam is None:
            return
        reader = CatalogLinkReader(self.deps.catalog_source, keep=exam.catalog_link)
        answer = ask_exam_details_with_folder("Klausurdaten bearbeiten", ExamDetails.of(exam), Path(exam.folder_path), reader)
        if answer is None:
            return
        details, folder_name = answer
        link = reader.link_for(details.catalog_path)
        if self._controller.edit_exam_details_immediate(exam=exam, details=details, folder_name=folder_name, catalog_link=link) is not None:
            self.refresh_exam_content_in_place()
