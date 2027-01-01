from __future__ import annotations

from typing import Sequence

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.page_origin_texts import new_for_text
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_origin import new_places
from korrektor.core.domain.submission_roster import uneven_page_counts
from korrektor.core.domain.task_regions import next_free_label, shared_page_problem

from bw_gui.runtime import ui, widgets
from bw_gui.widgets import Switch

UNEVEN_PAGES_HINT = "ungleiche Seitenzahlen: Fehlt bei jemandem eine Seite, trag sie zuerst in der Scan-Werkstatt ein"


class MainWindowReadingMixin:
    def _build_reading_view_nav_bar(self) -> None:
        widgets.Label(self._reading_view, textvariable=self._reading_mode_title_var, style="Title.TLabel").pack(anchor=ui.W)
        widgets.Label(self._reading_view, textvariable=self._reading_info_var, style="Muted.TLabel").pack(anchor=ui.W, pady=(4, 8))

        reading_nav = widgets.Frame(self._reading_view, style="Surface.TFrame")
        reading_nav.pack(fill=ui.X, pady=(0, 8))

        back_to_detail_button = widgets.Button(
            reading_nav,
            text="Zurück zur Klausur",
            style="Action.Tinted.TButton",
            command=self._leave_reading_view,
        )
        back_to_detail_button.pack(side=ui.LEFT)
        self._attach_hover_help(back_to_detail_button, label="Zur Klausurdetailansicht zurück", intent=UiIntent.GLOBAL_ESCAPE)

        # In the row both steps share, so there is one set of buttons.
        self._build_zoom_controls(reading_nav, self._reading_zoom_info_var).pack(side=ui.LEFT, padx=(8, 0))

        self._finish_reading_button = widgets.Button(
            reading_nav,
            text="Zuschnitt abschließen",
            style="Action.Primary.TButton",
            command=self._finish_reading_mode,
        )
        self._finish_reading_button.pack(side=ui.RIGHT)
        self._attach_hover_help(self._finish_reading_button, label="Zuschnitt abschließen", shortcut=None)

        self._zuschnitt_step_button = widgets.Button(
            reading_nav,
            text="Schritt 2: Einzelseiten ►",
            style="TButton",
            command=self._toggle_zuschnitt_step,
        )
        self._zuschnitt_step_button.pack(side=ui.RIGHT, padx=(0, 8))
        self._attach_hover_help(
            self._zuschnitt_step_button, label="Zwischen Schritt 1 (Superseiten) und Schritt 2 (Einzelseiten) wechseln", shortcut=None
        )

        self._reading_toolbar = widgets.Frame(self._reading_view, style="Surface.TFrame")
        self._reading_toolbar.pack(fill=ui.X)
        self._reading_student_dropdown, self._reading_page_dropdown = self._build_zuschnitt_nav(
            self._reading_toolbar, self._on_reading_student_picked, self._on_reading_page_picked
        )

        self._superpage_toggle = Switch(
            self._reading_toolbar,
            text="Superseite",
            variable=self._superpage_var,
            on_change=lambda _on: self._on_superpage_toggle(),
        )
        self._superpage_toggle.pack(side=ui.RIGHT)
        self._build_template_regions_button(self._reading_toolbar)
        self._attach_hover_help(
            self._superpage_toggle,
            label="Alle PDFs der aktuellen Seite als dunkle Superposition anzeigen",
            shortcut=None,
        )
    def _start_reading_mode(self) -> None:
        """Enter Einlesemodus, resetting any active extra/naming/correction mode."""
        if not self._current_exam or not self._current_exam.students:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Klausur öffnen.")
            return
        if not self._confirm_leave_scan_workshop():
            return
        self._stop_correction_mode(silent=True)
        self._extra_mode_active = False
        self._reading_active = True
        self._reading_student_cursor = 0
        self._reading_page = 1
        self._selected_region_id = None
        self._selected_region_kind = None
        self._set_detail_submode("reading")
        self._show_view("reading")
        self._refresh_region_editor()
        self._render_current_reading_page()
        self._status_var.set("Zuschnitt aktiv" + (f" - {UNEVEN_PAGES_HINT}" if uneven_page_counts(self._current_exam.students) else ""))
        self._offer_template_regions_on_start()

    def _change_reading_page(self, delta: int) -> None:
        """↑/↓ and "▲ Seite"/"Seite ▼" in Schritt 1: previous/next page (no wrap-around).

        Clamped to the current PDF (pages missing in the scan are passed over), with
        the Superseite on to the longest Abgabe. The
        Abgabe changes in `_change_reading_student` (←/→, Zuschnitt navigation).
        """
        if not self._reading_active:
            return
        new_page = self._reading_page + delta
        if bool(self._superpage_var.get()):
            self._reading_page = max(1, min(self._max_available_page(), new_page))
        else:
            student = self._get_reading_student()
            if student is None:
                return
            self._reading_page = student.nearest_page(new_page, 1 if delta > 0 else -1)
        self._render_current_reading_page()

    def _get_reading_student(self) -> StudentExam | None:
        if not self._current_exam or not self._current_exam.students:
            return None
        return self._current_exam.students[self._reading_student_cursor]

    def _render_current_reading_page(self, *, turn_direction: int = 1) -> None:
        """Show the current page of the current Abgabe (or the Superseite) and preload the neighbour.

        Args:
            turn_direction: The way the user last turned between Abgaben (``-1``
                after "◄"); the next PDF that way is read in the background (S2b).
        """
        student = self._get_reading_student()
        if student is None or self._current_exam is None:
            return
        self._sync_reading_nav_dropdowns()

        if bool(self._superpage_var.get()):
            used = self._render_superposed_page(students=self._current_exam.students, page_number=self._reading_page)
            max_page = self._max_available_page()
            if used > 0:
                new = sum(self._reading_page in new_places(self._current_exam, item) for item in self._current_exam.students)
                parts = ("Superseite", f"Seite {self._reading_page}/{max_page}", f"Quellen: {used}", new_for_text(new))
                self._reading_info_var.set(" | ".join(part for part in parts if part))
            return

        self._render_pdf_page(student=student, page_number=self._reading_page)
        everyone = range(len(self._current_exam.students))
        self._preload_neighbour_pdf(everyone, self._reading_student_cursor, turn_direction)

        extra_marker = " (nicht alle haben diese Seite – Bereiche hier in Schritt 2)" if shared_page_problem(self._current_exam, self._reading_page) else ""
        self._reading_info_var.set(
            f"{student.display_name} | Seite {self._reading_page}/{student.place_count}{extra_marker}"
        )

    def _on_superpage_toggle(self) -> None:
        if not self._reading_active:
            self._superpage_var.set(False)
            return
        if not self._commit_reading_fields_if_possible():
            self._superpage_var.set(not self._superpage_var.get())
            return
        if bool(self._superpage_var.get()):
            self._reading_page = min(self._reading_page, self._max_available_page())
            self._status_var.set("Superseite aktiv")
        else:
            student = self._get_reading_student()
            if student is not None:
                self._reading_page = student.nearest_page(self._reading_page)
            self._status_var.set("Superseite aus")
        self._render_current_reading_page()

    def _max_available_page(self) -> int:
        if self._current_exam is None or not self._current_exam.students:
            return 1
        return max(max(student.place_count, 1) for student in self._current_exam.students)

    def _render_superposed_page(self, *, students: Sequence[StudentExam], page_number: int) -> int:
        """Show the Superseite composite on the Zuschnitt canvas; returns how many people's pages it holds (0 = none)."""
        built = self._build_superposed_pixmap(
            students=students, page_number=page_number, scale_for=self._reading_page_scale
        )
        if built is None:
            self._clear_reading_page()
            self._reading_info_var.set("Superseite: Keine renderbaren Seiten vorhanden")
            return 0
        pixmap, reference_rect, source_count = built
        self._show_reading_page(pixmap, reference_rect)
        return source_count

    def _focus_reading_task_input(self) -> None:
        """Move focus into the Aufgaben/Punkte editor after a region is drawn or clicked.

        With a bare letter ("C") in it the cursor stands before it, so the
        missing number can be typed at once; otherwise all is selected.
        """
        number_missing = self._current_exam is not None and self._codes_without_number(self._parse_task_editor_text(self._task_editor_text()).items)
        if self._assignment_mode_var.get() == "form":
            self._form_tasks_text.focus_set()
            if number_missing:
                self._form_tasks_text.mark_set(ui.INSERT, "1.0")
            return
        self._quick_tasks_entry.focus_set()
        if number_missing:
            self._quick_tasks_entry.selection_clear()
            self._quick_tasks_entry.icursor(0)
        else:
            self._quick_tasks_entry.selection_range(0, ui.END)

    def _next_area_label(self) -> str:
        """Return the first area-code label not already used by a region or draft.

        Collision-safe by construction: scans the labels actually in use
        (committed regions and open standard drafts) instead of deriving a
        label purely from a count, which broke whenever the count and the
        real labels in use fell out of sync (the root cause of duplicate
        `assigned_area_codes` collapsing regions in Korrekturmodus).
        """
        if self._current_exam is None:
            return "A"
        used = {
            region.assigned_area_codes[0].strip().upper()
            for region in self._current_exam.regions
            if region.assigned_area_codes and region.assigned_area_codes[0].strip()
        }
        used.update(
            draft.area_codes[0].strip().upper()
            for draft in self._draft_regions.values()
            if draft.area_codes and draft.area_codes[0].strip()
        )
        return next_free_label(used)

    def _finish_reading_mode(self) -> None:
        """Mark Einlesemodus complete for the current exam and leave the reading view.

        Refused while drafts without saved tasks are open (both steps): one
        error dialog lists them (`_refuse_finish_with_open_drafts`). What is
        typed for the selected region or draft is committed first, since clicking a
        button does not take the focus from the task field (no FocusOut
        commit); a rejected input stops here with its own message. The view
        also stays open when the controller did not finish (``None``: "Nein"
        to missing Superseiten, or a save conflict).
        """
        if not self._current_exam or not self._controller:
            return
        if not self._commit_reading_fields_if_possible():
            return
        if self._refuse_finish_with_open_drafts():
            return
        updated = self._controller.finish_reading_mode(exam=self._current_exam)
        if updated is None:
            return
        self._current_exam = updated
        self._apply_detail_labels(updated)
        self._reading_active = False
        self._reading_info_var.set("Zuschnitt: abgeschlossen")
        self._show_detail_mode()
