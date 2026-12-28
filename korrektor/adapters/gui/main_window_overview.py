from __future__ import annotations

from pathlib import Path
from typing import Iterable

from korrektor.adapters.gui.local_keys import ENTER, bind_widget_keys
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.adapters.gui.view_models import ExamOverviewRow
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.progress import ProgressCalculator

from bw_gui.files import query
from bw_gui.runtime import bind_click, treeview_selection, ui, widgets


class MainWindowOverviewMixin:
    def _initial_load(self) -> None:
        """Finish interrupted deletions and fill the overview; then show what that or the startup storage migration did (if anything)."""
        finished = ""
        if self._controller:
            finished = self._finish_interrupted_deletions()
            self._controller.refresh_exam_overview()
        notice = getattr(self.deps, "exam_storage_notice", None) or finished
        if notice:
            self.set_status(notice)

    def _build_overview_view(self) -> None:
        widgets.Label(self._overview_view, text="Übersicht", style="Title.TLabel").pack(anchor=ui.W)

        overview_actions = widgets.Frame(self._overview_view, style="Surface.TFrame")
        overview_actions.pack(fill=ui.X, pady=(8, 10))

        create_exam_button = widgets.Button(
            overview_actions,
            text="Neue Klausur",
            style="Action.Primary.TButton",
            command=lambda: self._controller and self._controller.create_exam(),
        )
        create_exam_button.pack(side=ui.LEFT)
        self._attach_hover_help(create_exam_button, label="Neue Klausur erstellen", intent=UiIntent.GLOBAL_CREATE_EXAM)

        open_exam_button = widgets.Button(
            overview_actions,
            text="Klausur öffnen",
            style="Action.Tinted.TButton",
            command=lambda: self._controller and self._controller.open_selected_exam(),
        )
        open_exam_button.pack(side=ui.LEFT, padx=(10, 0))
        self._attach_hover_help(open_exam_button, label="Ausgewählte Klausur öffnen", shortcut=ENTER)

        delete_exam_button = widgets.Button(
            overview_actions,
            text="Klausur löschen",
            style="TButton",
            command=lambda: self._controller and self._controller.delete_selected_exam(),
        )
        delete_exam_button.pack(side=ui.LEFT, padx=(10, 0))
        self._attach_hover_help(delete_exam_button, label="Ausgewählte Klausur löschen", shortcut=None)

        self._build_retention_hint()
        self._tree = widgets.Treeview(
            self._overview_view,
            columns=("name", "read", "corr", "regions", "done", "complete", "flags"),
            show="headings",
            height=18,
        )
        headings = {
            "name": "Klausur",
            "read": "Zuschnitt %",
            "corr": "Korrektur %",
            "regions": "Bereiche",
            "done": "Aufgaben fertig",
            "complete": "Vollständig",
            "flags": "Offen",
        }
        widths = {"name": 250, "read": 100, "corr": 100, "regions": 90, "done": 90, "complete": 100, "flags": 110}
        for key in headings:
            self._tree.heading(key, text=headings[key])
            self._tree.column(key, width=widths[key], anchor=ui.CENTER if key != "name" else ui.W)
        self._tree.pack(fill=ui.BOTH, expand=True)
        bind_click(self._tree, self._open_selected_exam_from_overview, count=2)
        bind_widget_keys(self._tree, ((ENTER, "overview.open", self._open_selected_exam_from_overview),))

    def _open_selected_exam_from_overview(self, _event=None) -> None:
        """Doppelklick/Enter in der Klausurübersicht: ausgewählte Klausur öffnen (Ereignis läuft weiter)."""
        if self._controller:
            self._controller.open_selected_exam()

    def render_overview_rows(self, rows: list[ExamOverviewRow]) -> None:
        self._rows_by_tree_id.clear()
        for item in self._tree.get_children():
            self._tree.delete(item)

        for row in rows:
            tree_id = self._tree.insert(
                "",
                ui.END,
                values=(
                    row.exam_name,
                    f"{row.reading_percent:.0f}",
                    f"{row.correction_percent:.0f}",
                    row.region_count,
                    row.corrected_task_count,
                    "Ja" if row.reading_complete else "Nein",
                    "Ja" if row.has_open_flags else "Nein",
                ),
            )
            self._rows_by_tree_id[tree_id] = row

        children = self._tree.get_children()
        if children:
            treeview_selection.set(self._tree, [children[0]])
            self._tree.focus(children[0])

        self._show_retention_hint()
        self._status_var.set(f"{len(rows)} Klausuren geladen")

    def get_selected_row(self) -> ExamOverviewRow | None:
        selection = self._tree.selection()
        if selection:
            return self._rows_by_tree_id.get(selection[0])
        children = self._tree.get_children()
        if not children:
            return None
        first = children[0]
        treeview_selection.set(self._tree, [first])
        self._tree.focus(first)
        return self._rows_by_tree_id.get(first)

    def open_exam_detail(self, exam: ExamProject, exam_file: Path) -> None:
        """Show the Klausur-Detail view for `exam`, resetting all mode state (and the PDF cache, see below).

        Switching to another exam first writes the previous one's pending PDFs
        (`_flush_pending_pdfs`); reopening the same exam does not - it is
        reloaded because the file changed, so the copy in memory is outdated;
        its open Zuschnitt drafts are kept where they still fit
        (`_keep_placeable_drafts`), another exam's are dropped. A Werkstatt
        session ends here; the ways in refuse while it has pending edits
        (`_scan_edits_pending`).
        """
        same_exam = self._current_exam is not None and self._current_exam.exam_id == exam.exam_id
        self._learn_from_open_exam()
        if self._current_exam is not None and not same_exam:
            self._flush_pending_pdfs()
        self._end_scan_session()
        self._close_all_cached_documents()
        self._detail_exam_file = exam_file
        self._current_exam = exam
        self._student_cursor = 0
        self._reading_active = False
        self._reading_student_cursor = 0
        self._reading_page = 1
        self._superpage_var.set(False)
        self._extra_mode_active = False
        self._extra_sequence = []
        self._extra_cursor = 0
        self._pending_student_names.clear()
        self._end_naming_window()
        self._correction_mode_active = False
        self._correction_student_indices = []
        self._correction_cursor = 0

        self._refresh_correction_start_choices(exam)
        self._apply_detail_labels(exam)
        self._refresh_grading_scale_assignment_choices()
        self._status_var.set(f"Detailansicht: {exam.exam_name}")
        self._reading_info_var.set("Zuschnitt: bereit")
        self._clear_reading_page()
        if same_exam:  # reload (undo/redo): open Zuschnitt drafts stay where they still fit
            self._keep_placeable_drafts(exam)
        else:
            self._discard_drafts()
        self._hide_correction_controls()
        self._close_extra_popup()
        self._selected_region_id = None
        self._selected_region_kind = None
        self._clear_pending_redraw()
        self._refresh_region_editor()
        self._show_detail_mode()

    def on_exam_deleted(self, exam_id: str) -> None:
        if self._current_exam is None:
            return
        if self._current_exam.exam_id != exam_id:
            return
        self._return_to_overview(ask=False)

    def on_exam_index_dir_changed(self, index_root: Path) -> None:
        self._exam_index_dir_value = str(index_root)
        self._return_to_overview(ask=False)
        self._finish_interrupted_deletions()

    def sync_current_exam_from_repository(self) -> None:
        """Reopen the current exam from disk after a "lifecycle" change (mode state is reset).

        Finds the exam in its folder, or - after its folder was renamed or a
        rename was undone - in the folder the Klausurliste now names for its
        ``exam_id``; only if neither exists, back to the overview.
        """
        if self._current_exam is None:
            return

        repo = self.deps.exam_repository
        exam_file = repo.exam_file_for(self._current_exam)
        if not query.exists(exam_file):
            exam_file = repo.exam_file_for_id(self._current_exam.exam_id)
        if exam_file is None or not query.exists(exam_file):
            self._return_to_overview(ask=False)
            return

        exam = self.deps.exam_repository.load_exam(exam_file)
        self.open_exam_detail(exam, exam_file)

    def refresh_exam_content_in_place(self) -> None:
        """Reload the current exam's data after a "content"-context undo/redo, keeping the active mode intact.

        Unlike `sync_current_exam_from_repository()`/`open_exam_detail()`
        (used for "lifecycle" undo/redo - the exam itself was created/
        deleted, or the index directory changed), this must NOT reset
        `_correction_mode_active`, cursors, the active view, or any
        selection - those are plain Python attributes the reload leaves
        untouched on purpose, so `Strg+Z`/`Strg+Y` on a content mutation
        (annotation placed/moved/..., a score saved, a region edited, a
        student renamed) stays in whatever mode/view the user was already
        in. It is a best-effort "keep the editor context" refresh, not a
        guarantee: if the undone/redone action itself makes a current
        selection obsolete (e.g. undoing "Markierung gesetzt" removes the
        annotation that was selected), that selection is expected to
        disappear - `_selected_correction_annotation()` already guards
        against a stale `annotation_id` on its own, so no extra handling is
        needed here for that case.

        The Zuschnitt (`_refresh_zuschnitt_after_reload`), the Scan-Werkstatt
        and the Korrekturmodus get a targeted re-render here;
        `_apply_detail_labels`/`_refresh_region_editor` are refreshed
        unconditionally since they are cheap and harmless regardless of the
        active view (same two calls `open_exam_detail` already makes).
        """
        if self._current_exam is None:
            return

        exam_file = self.deps.exam_repository.exam_file_for(self._current_exam)
        if not query.exists(exam_file):
            self._return_to_overview(ask=False)
            return

        self._current_exam = self.deps.exam_repository.load_exam(exam_file)
        self._apply_detail_labels(self._current_exam)
        self._refresh_region_editor()
        self._refresh_zuschnitt_after_reload()
        self._refresh_scan_workshop_after_reload()
        self._refresh_grading_scale_assignment_choices()
        # The evaluation window shows feedback-page status and scores: reload it too
        # (undo/redo of a feedback page or a score must never leave it stale).
        self._refresh_evaluation_if_open()

        if self._correction_mode_active:
            # Reload points, comment and horizon from disk: an undone/redone score must show
            # its restored value, or the next commit would silently re-save the stale field
            # and undo the undo. Safe for typed input: the menu undo/redo commits the form
            # first (`_menu_undo`), and Strg+Z/Strg+Y are blocked inside text fields.
            self._refresh_correction_task_meta(load_saved_points=True)
            self._refresh_correction_nav_dropdowns()
            self._render_correction_preview()
            self._refresh_correction_completion_controls()
            if hasattr(self, "_refresh_correction_sync_info"):
                self._refresh_correction_sync_info()

    def _apply_detail_labels(self, exam: ExamProject) -> None:
        progress = ProgressCalculator().compute(exam)

        parts = (("Name", exam.exam_name), ("Kurs", exam.course), ("Klasse", exam.school_class), ("Fach", exam.subject))
        extras = ["Abschlussprüfung"] if exam.is_final_exam else []
        self._detail_name.set(" · ".join([*(f"{label}: {value}" for label, value in parts if value), *extras]))
        self._detail_pages.set(f"Standardseiten: {exam.standard_page_count}")
        incomplete = sum(bool(student.missing_pages) for student in exam.students)
        missing = f" (bei {incomplete} {'Person' if incomplete == 1 else 'Personen'} fehlen Seiten)" if incomplete else ""
        self._detail_students.set(f"Schüler:innen: {len(exam.students)}{missing}")
        self._detail_regions.set(f"Fertig korrigiert {progress.corrected_task_count}/{progress.total_task_count} Aufgaben")
        flags = []
        if progress.has_unassigned_extra_pages:
            flags.append("Einzelseiten offen")
        if progress.has_missing_page_markings:
            flags.append("Seitenmarkierung fehlt")
        self._detail_status.set("Status: " + (", ".join(flags) if flags else "Keine offenen Warnungen"))
        self._refresh_active_student_label()

    def set_status(self, text: str) -> None:
        self._status_var.set(text)

    def _close_all_cached_documents(self) -> None:
        """Drop every cached PDF document (`PdfDocumentCache.clear`).

        The views address PDFs by file name, which is only unique *within*
        one exam - two exams commonly both contain e.g. ``Abgabe_01.pdf``
        (import split). Runs whenever an exam is opened and when returning
        to the overview, so the next exam never shows the previous one's
        pages and its PDFs no longer take memory.
        """
        self._pdf_documents.clear()

    def release_exam_files(self) -> None:
        """Let go of every open handle into exam folders before one is renamed (Windows locks open files).

        Closes the cached PDFs and the windows that keep paths or data of the
        open exam (Auswertung, Sammelexport, Namen, Einzelseiten) and drops a
        Scan-Werkstatt session (the caller refuses while it has pending
        edits). The exam is reopened afterwards (`sync_current_exam_from_repository`).
        """
        self._close_all_cached_documents()
        self._close_evaluation_popup()
        self._close_batch_export_popup()
        self._end_naming_window()
        self._close_extra_popup()
        self._end_scan_session()

    def invalidate_doc_cache(self, pdf_filenames: Iterable[str]) -> None:
        """Forget the cached documents of ``pdf_filenames`` (`PdfDocumentCache.invalidate`).

        Called after Korrektor itself renamed, replaced or rewrote these
        files (naming, Scan-Werkstatt, Statistikseite, write-back) and before
        replaying such a step on undo/redo. Cached documents hold no file
        handle, so this is no longer needed for Windows locks; it releases
        the memory at once and makes the next view read the new file even
        if size and time happen to match.
        """
        self._pdf_documents.invalidate(pdf_filenames)

    def _refresh_active_student_label(self) -> None:
        if self._active_view not in {"reading", "correction"}:
            self._active_student.set("Aktive Person: -")
            return

        if not self._current_exam or not self._current_exam.students:
            self._active_student.set("Aktive Person: -")
            return

        if self._correction_mode_active and self._correction_student_indices:
            idx = self._correction_student_indices[self._correction_cursor]
            student = self._current_exam.students[idx]
            self._active_student.set(
                f"Aktive Person: {student.display_name} ({self._correction_cursor + 1}/{len(self._correction_student_indices)}) | Aufgabe {self._selected_correction_task()[0] or '-'}"
            )
            return

        if not self._reading_active and not self._extra_mode_active:
            self._active_student.set("Aktive Person: -")
            return

        if self._extra_mode_active and self._extra_sequence:
            student_index, _page_number = self._extra_sequence[self._extra_cursor]
            student = self._current_exam.students[student_index]
            self._active_student.set(
                f"Aktive Person: {student.display_name} ({self._extra_cursor + 1}/{len(self._extra_sequence)})"
            )
            return

        student = self._current_exam.students[self._reading_student_cursor]
        self._active_student.set(
            f"Aktive Person: {student.display_name} ({self._reading_student_cursor + 1}/{len(self._current_exam.students)})"
        )

    def _move_student(self, delta: int) -> None:
        if not self._current_exam or not self._current_exam.students:
            return
        self._commit_points_if_possible()
        if self._correction_mode_active and self._correction_student_indices:
            self._change_correction_student(delta)
            return
        self._student_cursor = (self._student_cursor + delta) % len(self._current_exam.students)
        self._refresh_active_student_label()
        self._focus_first_input_field()
