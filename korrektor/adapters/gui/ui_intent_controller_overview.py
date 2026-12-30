from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from korrektor.adapters.gui.dialog_services import choicedialog, filedialog, messagebox
from korrektor.adapters.gui.catalog_link_reader import CatalogLinkReader
from korrektor.adapters.gui.exam_details_form import ask_exam_details, ask_many_exam_details
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.adapters.gui.import_split_session import SplitExamFolder
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.adapters.gui.view_models import ExamOverviewRow
from bw_gui.dialogs import ChoiceOption

_SOURCE_FOLDER = "folder"
_SOURCE_SPLIT = "split"


class UiIntentControllerOverviewMixin:
    def _apply_exam_index_dir(self, target: Path) -> None:
        """Switch the Klausurliste folder; legacy exam files found there are migrated into their folders."""
        self._deps.settings_repository.change(exam_index_dir=target)
        self._deps.exam_repository.set_index_root(target)
        report = self._deps.exam_repository.migrate_legacy_index()
        self._app.on_exam_index_dir_changed(target)
        self.refresh_exam_overview()
        notice = report.status_text()
        if notice:
            self._app.set_status(notice)

    def refresh_exam_overview(self) -> None:
        """Rebuild the exam overview list from a single load pass.

        `ListExamsUseCase.execute()` already loads and parses every exam file
        once; it must not be followed by a second directory-wide reload just
        to look up `exam_id`/`exam_name`/the source path, since `exam_file`
        is already carried on each `ExamOverview` result. A file that fails
        to load is skipped (not shown) rather than aborting the whole
        overview; if any did, a short status hint names how many and the
        first one, instead of a popup on every refresh.
        """
        overviews, load_errors = self._deps.list_exams_usecase.execute()
        rows = [
            ExamOverviewRow(
                exam_id=item.exam_id,
                exam_name=item.exam_name,
                reading_percent=item.reading_percent,
                correction_percent=item.correction_percent,
                region_count=item.region_count,
                corrected_task_count=item.corrected_task_count,
                reading_complete=item.reading_complete,
                has_open_flags=item.has_unassigned_extra_pages or item.has_missing_page_markings,
                source_file=item.exam_file,
                origin=item.origin,
            )
            for item in overviews
        ]
        self._app.render_overview_rows(rows)
        if load_errors:
            first = load_errors[0]
            suffix = f" ({len(load_errors) - 1} weitere)" if len(load_errors) > 1 else ""
            self._app.set_status(
                f"{len(load_errors)} Klausur(en) übersprungen - fehlerhaft: {first.exam_file.name}: {first.message}{suffix}"
            )

    def create_exam(self) -> None:
        """"Neue Klausur" (button, menu, Ctrl+N): ask how the submissions are available, then create the exam.

        - "Ordner mit einzelnen Abgaben": the previous flow (folder dialog,
          then `_create_exam_from_folder`).
        - "Große PDF(s) aufteilen": opens the PDF import wizard with
          `_create_exam_from_split` as completion callback; the exam is
          created automatically from the split folder. If an import is
          already running, the wizard rejects the call (and says so) - the
          callback is then never bound.
        """
        choice = choicedialog.askchoice(
            "Neue Klausur",
            "Wie liegen die Abgaben vor?",
            (
                ChoiceOption(
                    _SOURCE_FOLDER,
                    "Ordner mit einzelnen Abgaben",
                    "Eine PDF pro Schüler:in liegt schon in einem Ordner.",
                ),
                ChoiceOption(
                    _SOURCE_SPLIT,
                    "Große PDF(s) aufteilen",
                    "Eine oder mehrere Sammel-PDFs im Importmodus aufteilen; danach wird die Klausur automatisch angelegt.",
                ),
            ),
        )
        if choice == _SOURCE_FOLDER:
            folder = filedialog.askdirectory(title="Klausurordner wählen")
            if folder:
                self._create_exam_from_folder(Path(folder))
        elif choice == _SOURCE_SPLIT:
            if not self._app.open_import_split_wizard(on_split_complete=self._create_exam_from_split):
                self._app.set_status("Neue Klausur: PDF-Import nicht gestartet")

    def _create_exam_from_split(self, folders: Sequence[SplitExamFolder]) -> None:
        """Completion callback of the import wizard: one exam per freshly split folder, then open the first in the Scan-Werkstatt.

        Uses the names typed in the wizard as display names. Name, Klasse
        and Fach of *all* exams are asked in one form (one section per
        folder, name prefilled with the folder name = the Klausur name of
        the wizard) - never one prompt after another. The wizard only writes
        into folders without exam data, so no adoption is needed here.
        Folders whose exam was not created (form cancelled or an error) are
        listed in one message, so split PDFs are never silently orphaned.
        """
        created = []
        missing: list[Path] = []
        reader = CatalogLinkReader(self._deps.catalog_source)
        answers = ask_many_exam_details(
            "Neue Klausur", [(item.folder.name, ExamDetails(item.folder.name)) for item in folders], reader
        )
        for position, item in enumerate(folders):
            result = None
            if answers is not None:
                details = answers[position]
                result = self._create_exam_with_history(
                    item.folder, details, display_name_by_filename=item.display_name_by_filename,
                    catalog_link=reader.link_for(details.catalog_path),
                )
            if result is None:
                missing.append(item.folder)
            else:
                created.append(result)
        if created:
            self._open_created_exam(created[0])
        if missing:
            listing = "\n".join(str(folder) for folder in missing)
            messagebox.showinfo(
                "Neue Klausur nicht angelegt",
                f"Die aufgeteilten PDFs liegen in:\n{listing}\n\n"
                "Du kannst den Ordner später über 'Neue Klausur' → 'Ordner mit einzelnen Abgaben' öffnen.",
            )

    def _create_exam_from_folder(
        self, folder: Path, *, display_name_by_filename: Mapping[str, str] | None = None
    ) -> bool:
        """Ask name, Klasse and Fach in one form, create the exam for ``folder``, open it in the Scan-Werkstatt.

        Returns ``True`` if the exam was created, ``False`` if the user
        cancelled the form or creation failed (the error is shown).
        ``display_name_by_filename`` is passed through to `CreateExamUseCase`.
        If the folder already holds exam data (``korrektor_klausur.json``, e.g.
        copied from another PC), that exam is adopted instead of creating a
        new one (`_adopt_existing_exam`) - existing data is never overwritten.
        """
        analysis = self._deps.adopt_exam_usecase.analyze(folder)
        if analysis is not None:
            return self._adopt_existing_exam(analysis)
        reader = CatalogLinkReader(self._deps.catalog_source)
        details = ask_exam_details("Neue Klausur", ExamDetails(folder.name), reader)
        if details is None:
            return False
        result = self._create_exam_with_history(
            folder, details, display_name_by_filename=display_name_by_filename, catalog_link=reader.link_for(details.catalog_path)
        )
        if result is None:
            return False
        self._open_created_exam(result)
        return True

    def _open_created_exam(self, result) -> None:
        """Refresh the overview, open a just created exam and enter its first step, the Scan-Werkstatt.

        The same for every new exam, split from a Sammel-PDF or made from a
        folder of single PDFs: pages are sorted and straightened before the
        Zuschnitt. An adopted exam (`_adopt_existing_exam`) already has its
        data and opens in the Klausuransicht instead. A linked Blattwerk exam whose
        layout is missing or outdated gets its notice here, once per creation (several
        exams split from one Sammel-PDF share the `.kbw`, `_report_layout`).
        """
        self.refresh_exam_overview()
        self._app.open_exam_detail(result.exam, result.exam_file)
        self._app.start_scan_workshop_for_current_exam()
        self._report_layout(result.exam.catalog_link)

    def _create_exam_with_history(
        self,
        folder: Path,
        details: ExamDetails,
        *,
        display_name_by_filename: Mapping[str, str] | None = None,
        catalog_link: CatalogLink | None = None,
    ):
        """Create the exam for ``folder`` from already asked ``details`` (with undo entry), without opening it.

        The one place that creates an exam (folder flow and import flow);
        tracked by the history guardrail as a tail-helper. Returns the
        `CreateExamUseCase` result, or ``None`` if creation failed (the
        error is shown).
        """
        try:
            result = self._deps.create_exam_usecase.execute(
                folder_path=folder,
                exam_name=details.name,
                school_class=details.school_class,
                subject=details.subject,
                display_name_by_filename=display_name_by_filename,
                catalog_link=catalog_link,
                course=details.course,
                is_final_exam=details.is_final_exam,
            )
        except Exception as exc:  # pragma: no cover - UI messaging
            messagebox.showerror("Fehler", str(exc))
            return None

        payload = result.exam.to_dict()
        exam_file = result.exam_file
        self._record_history_action(
            description=f"Klausur angelegt: {result.exam.exam_name}",
            undo=lambda: self._deps.exam_repository.delete_exam(exam_file),
            redo=lambda: self._write_exam_payload(exam_file, payload),
            context="lifecycle",
        )
        return result

    def open_selected_exam(self) -> None:
        """Open the exam selected in the overview, reporting a broken file instead of crashing.

        A structurally invalid exam (see `validate_regions`) or an
        unsupported legacy schema raises here; the user gets a clear error
        naming the file instead of an unhandled exception.
        """
        selected = self._app.get_selected_row()
        if selected is None:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Klausur auswählen.")
            return

        try:
            exam = self._deps.load_exam_usecase.execute(exam_file=selected.source_file)
        except Exception as exc:
            messagebox.showerror("Klausur fehlerhaft", f"'{selected.source_file.name}' konnte nicht geöffnet werden:\n{exc}")
            return
        self._app.open_exam_detail(exam, selected.source_file)

    def update_exam_index_dir(self, raw_path: str) -> Path | None:
        try:
            normalized = self._deps.settings_repository.normalize_exam_index_dir(raw_path)
        except Exception as exc:
            messagebox.showerror("Ungültiger Pfad", str(exc))
            return None

        current = self._deps.exam_repository.index_root
        if normalized == current:
            self._app.set_status(f"JSON-Ablagepfad unverändert: {normalized}")
            return normalized

        self._apply_exam_index_dir(normalized)
        self._record_history_action(
            description=f"JSON-Ablagepfad geändert: {normalized}",
            undo=lambda: self._apply_exam_index_dir(current),
            redo=lambda: self._apply_exam_index_dir(normalized),
            context="lifecycle",
        )
        self._app.set_status(f"JSON-Ablagepfad aktualisiert: {normalized}")
        return normalized
