from __future__ import annotations

from pathlib import Path

from bw_gui.files import FileAlreadyExistsError

from app.adapters.gui.dialog_services import filedialog, messagebox
from app.adapters.gui.import_split_session import SplitExamFolder
from app.adapters.gui.import_split_texts import (
    NOTHING_TO_WRITE_TEXT,
    discard_warning_text,
    invalid_names_text,
    split_summary_text,
    write_error_text,
)
from app.core.domain.pdf_split_groups import GroupedSplitPlan
from app.core.domain.pdf_split_naming import SplitSection
from app.infrastructure.pdf.pdf_splitter import SplitWriteError, write_split_outputs
from app.infrastructure.repositories.json_exam_repository import EXAM_DATA_FILENAME


class MainWindowImportSplitExportMixin:
    """"Aufteilen…": plan, confirm, write and hand over the result of the PDF import wizard.

    Error contract (V5): every expected failure is reported with a message,
    the wizard stays open with unchanged splits and names, and the rollback
    of `write_split_outputs` guarantees that no partial result stays in the
    target folder (files it could not remove are listed). With several
    Klausuren all subfolders are written in one `write_split_outputs` call,
    so the guarantee spans every folder. Only after a successful write does
    the session end; then the bound ``on_split_complete`` is called exactly
    once with one `SplitExamFolder` per Klausur. If that callback fails, the
    session is already over - the message names the folder so the split
    files can still be opened later.
    """

    def _run_import_split(self) -> None:
        """Run the split for the current session (button "Aufteilen…").

        Before anything is asked or written: names without a valid filename
        refuse the split (jump to the first one), and a split that would
        write nothing is refused. Unnamed sections are trash pages; when
        there are any, the user confirms dropping them every time ("Nein"
        jumps to the first one, e.g. when only the name was forgotten).
        """
        session = self._import_split_session
        view = self._import_split_view
        if session is None or view is None:
            return
        plan = session.plan()
        if plan.invalid_name_sections:
            self._report_import_split_error("Ungültige Namen", invalid_names_text(plan))
            self._jump_to_import_split_section(plan.invalid_name_sections)
            return
        if not plan.files:
            self._report_import_split_error("Nichts zu speichern", NOTHING_TO_WRITE_TEXT)
            return
        if plan.discarded_sections and not messagebox.askyesno(
            "Seiten ohne Namen verwerfen?", discard_warning_text(plan), parent=view.popup
        ):
            self._jump_to_import_split_section(plan.discarded_sections)
            return

        output_dir = self._ask_import_split_output_dir(plan, creates_exam=session.creates_exam)
        if output_dir is None:
            self._focus_import_split_name_field()
            return

        view.info_var.set("Aufteilen läuft…")
        view.popup.update_idletasks()
        try:
            created = write_split_outputs(session.document, plan.files, output_dir)
        except FileAlreadyExistsError as exc:
            self._report_import_split_error("Aufteilen nicht möglich", str(exc))
            return
        except SplitWriteError as exc:
            self._report_import_split_error("Aufteilen fehlgeschlagen", write_error_text(exc.cause, exc.leftover_files))
            return
        except ValueError as exc:
            self._report_import_split_error("Aufteilen nicht möglich", f"Interner Fehler bei der Dateinamenplanung:\n{exc}")
            return
        except Exception as exc:
            self._report_import_split_error("Aufteilen fehlgeschlagen", str(exc))
            return

        callback = session.on_split_complete
        folders = [
            SplitExamFolder(
                folder=output_dir / group.folder,
                display_name_by_filename={planned.filename: planned.display_name for planned in group.plan.files},
            )
            for group in plan.written_groups
        ]
        self._end_import_split_session()
        if callback is None:
            self.set_status(f"PDF aufgeteilt: {len(created)} Datei(en) in {output_dir}")
            messagebox.showinfo("Aufteilen abgeschlossen", split_summary_text(plan, output_dir, len(created)))
            return
        try:
            callback(folders)
        except Exception as exc:
            messagebox.showerror(
                "Klausur konnte nicht angelegt werden",
                f"{exc}\n\nDie aufgeteilten PDFs liegen in:\n{output_dir}\n\n"
                "Du kannst den Ordner später über 'Neue Klausur' → 'Ordner mit einzelnen Abgaben' öffnen.",
            )

    def _ask_import_split_output_dir(self, plan: GroupedSplitPlan, *, creates_exam: bool) -> Path | None:
        """Ask for the target folder; in the "Neue Klausur" flow no exam folder may hold PDFs or exam data yet.

        The exam folders are the target folder itself (one Klausur) or its
        per-Klausur subfolders (``plan.written_groups[*].folder``); with
        subfolders the target folder itself may contain anything. A Klausur
        of only trash pages writes nothing and is not checked.

        Splitting into an open exam (``session.target_folder`` set): no dialog,
        the files go straight into that folder; more than one Klausur is
        refused. Existing file names are refused by `write_split_outputs`
        (`FileAlreadyExistsError`), so no submission is ever overwritten.

        Returns ``None`` when the user cancels or a folder is rejected (the
        rejection is reported; the wizard stays open).
        """
        view = self._import_split_view
        session = self._import_split_session
        if session is not None and session.target_folder is not None:
            if len(plan.written_groups) > 1:
                self._report_import_split_error(
                    "Nur eine Klausur möglich",
                    "Die Abgaben kommen in die geöffnete Klausur - bitte alle Abschnitte derselben Klausur zuordnen.",
                )
                return None
            return session.target_folder
        raw = filedialog.askdirectory(
            title="Zielordner für die aufgeteilten PDFs wählen", parent=view.popup if view is not None else None
        )
        if not raw:
            return None
        output_dir = Path(raw)
        if not creates_exam:
            return output_dir
        exam_folders = [output_dir / group.folder for group in plan.written_groups]
        with_exam = [folder for folder in exam_folders if (folder / EXAM_DATA_FILENAME).exists()]
        if with_exam:
            self._report_import_split_error(
                "Ordner enthält bereits eine Klausur",
                f"In {_folder_list(with_exam)} liegen schon Klausurdaten (korrektor_klausur.json). "
                "Für eine neue Klausur bitte einen leeren Ordner wählen.",
            )
            return None
        with_pdfs = [folder for folder in exam_folders if _folder_contains_pdfs(folder)]
        if with_pdfs:
            self._report_import_split_error(
                "Ordner enthält bereits PDFs",
                f"In {_folder_list(with_pdfs)} liegen schon PDFs. "
                "Für eine neue Klausur bitte einen leeren Ordner wählen (oder im Dialog neu anlegen):\n"
                "alle PDFs im Klausurordner würden sonst mit als Abgaben geladen.",
            )
            return None
        return output_dir

    def _report_import_split_error(self, title: str, message: str) -> None:
        """Show an error over the wizard and restore its header; the session stays unchanged."""
        view = self._import_split_view
        messagebox.showerror(title, message, parent=view.popup if view is not None else None)
        self._refresh_import_split_view()
        self._focus_import_split_name_field()

    def _jump_to_import_split_section(self, sections: tuple[SplitSection, ...]) -> None:
        """Show the first of ``sections`` (after "Nein" on the discard question, or an invalid name)."""
        session = self._import_split_session
        starts = [section.start_page for section in sections]
        if session is not None and starts and session.go_to_page(min(starts)):
            self._refresh_import_split_view(page_changed=True)
        self._focus_import_split_name_field()


def _folder_list(folders: list[Path]) -> str:
    """``"Bio 10a"`` / ``"Bio 10a, Bio 10b"`` - folder names for a one-line error text."""
    return ", ".join(f"„{folder.name}“" for folder in folders)


def _folder_contains_pdfs(folder: Path) -> bool:
    """True if ``folder`` exists and already holds a ``.pdf`` file (any letter case)."""
    if not folder.is_dir():
        return False
    return any(child.is_file() and child.suffix.lower() == ".pdf" for child in folder.iterdir())
