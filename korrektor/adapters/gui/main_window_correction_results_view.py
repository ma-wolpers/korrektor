"""Korrektur-Schritt 2 "Ergebnisse eintragen": the page view, its targets and page navigation (Mixin).

Shows one whole page on the correction canvas - with "Superseite" the dark-wins
composite of every person who has that page (`_build_superposed_pixmap`),
otherwise the page of the person shown. It installs exactly one segment with
``holds_page_marks``, so the shared mark machinery (drawing, selecting,
dragging with the sync group, size/rotation/colour, delete, copy/paste) works
on the Seitenmarken unchanged and never sees region marks. The marks drawn
are those of the person shown ("Abgabe"); a value inserted on the Superseite
is one sync group, so dragging it moves it for everyone.

``self._results_page`` (1-based) is the shown page; it is clamped to what the
current view offers on every render (a person with fewer pages, switching
the Superseite off).
"""

from __future__ import annotations

from collections.abc import Hashable

import fitz

from korrektor.adapters.gui.main_window_correction_segments import PREVIEW_TARGET_WIDTH
from korrektor.core.domain.models import StudentExam
from korrektor.infrastructure.pdf.student_page import student_page

from bw_gui.runtime import ui


class MainWindowCorrectionResultsViewMixin:
    """Page view, targets and page navigation of Korrektur-Schritt 2."""

    def _results_correction_students(self) -> list[StudentExam]:
        """Every person of the correction (``_correction_student_indices``), in order."""
        if self._current_exam is None:
            return []
        return [self._current_exam.students[index] for index in self._correction_student_indices]

    def _results_page_limit(self) -> int:
        """Last page the current view offers: the longest PDF on the Superseite, else the shown person's."""
        if self._results_superpage_var.get():
            return max((student.place_count for student in self._results_correction_students()), default=1)
        student = self._current_correction_student()
        return student.place_count if student is not None else 1

    def _results_target_students(self) -> list[StudentExam]:
        """Who gets a value clicked on the shown page: every person with that page (Superseite) or the person shown."""
        page = self._results_page
        if self._results_superpage_var.get():
            return [student for student in self._results_correction_students() if student.has_page(page)]
        student = self._current_correction_student()
        return [student] if student is not None and student.has_page(page) else []

    def _results_page_items(self) -> list[tuple[Hashable, str]]:
        """Entries of the "Seite" dropdown: ``(page, "Seite 3")``.

        On the Superseite with "(n von m)" where not all have the page; in the
        single view with "(fehlt)" where the person's scan lacks it.
        """
        if not self._correction_in_results_step():
            return []
        students = self._results_correction_students()
        superpage, shown = self._results_superpage_var.get(), self._current_correction_student()
        items: list[tuple[Hashable, str]] = []
        for page in range(1, max(self._results_page_limit(), 1) + 1):
            having = sum(1 for student in students if student.has_page(page))
            suffix = f" ({having} von {len(students)})" if superpage and having < len(students) else ""
            if not superpage and shown is not None and not shown.has_page(page):
                suffix = " (fehlt)"
            items.append((page, f"Seite {page}{suffix}"))
        return items

    def _go_to_results_page(self, page: int) -> None:
        """Show ``page`` (clamped by the render) and update the dropdowns."""
        if not self._correction_in_results_step():
            return
        self._results_page = page
        self._correction_selected_annotation_id = None
        self._render_correction_preview()
        self._refresh_correction_nav_dropdowns()

    def _change_results_page(self, delta: int) -> None:
        """↑/↓ in Schritt 2: previous/next page, stopping at the first and last."""
        self._go_to_results_page(max(1, min(self._results_page_limit(), self._results_page + delta)))

    def _on_results_page_picked(self, page: Hashable) -> None:
        """"Seite" dropdown pick (user only)."""
        self._go_to_results_page(int(page))

    def _on_results_superpage_toggled(self) -> None:
        """"Superseite" switch: re-render the page (the page range and targets change with it)."""
        self._go_to_results_page(self._results_page)

    def _render_results_page(self) -> None:
        """Render the shown page as one page segment and draw the person's Seitenmarken on it."""
        canvas = self._correction_canvas
        canvas.delete("all")
        self._correction_segments = []
        self._correction_photos = []
        student = self._current_correction_student()
        if self._current_exam is None or student is None:
            self._correction_info_var.set("Ergebnisse: keine Daten")
            return
        self._results_page = max(1, min(self._results_page, self._results_page_limit()))
        page_number = self._results_page
        width = PREVIEW_TARGET_WIDTH * self._correction_zoom_percent / 100.0
        superpage = self._results_superpage_var.get()
        targets = self._results_target_students()
        try:
            if superpage:
                built = self._build_superposed_pixmap(students=targets, page_number=page_number, target_width=width)
                if built is None:
                    raise ValueError(f"Seite {page_number} lässt sich nicht darstellen")
                pix, rect = built[0], built[1]
            else:
                page = student_page(self._correction_document(student.pdf_filename), student, page_number)
                rect = page.rect
                zoom = width / max(rect.width, 1.0)
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=False)
        except Exception as exc:
            self._correction_info_var.set(f"Ergebnisse: {exc}")
            return
        photo = ui.PhotoImage(master=self.tk_root, data=pix.tobytes("ppm"), format="ppm")
        self._correction_photos.append(photo)
        canvas.create_image(0, 0, anchor=ui.NW, image=photo)
        canvas.configure(scrollregion=(0, 0, pix.width, pix.height))
        self._install_single_segment(
            region_id="", page_number=page_number, clip_box=(0.0, 0.0, rect.width, rect.height),
            scale=pix.width / max(rect.width, 1.0), height=float(pix.height), holds_page_marks=True,
        )
        self._render_correction_annotations()
        if superpage:
            where = f"Superseite: {len(targets)} {'Person' if len(targets) == 1 else 'Personen'} – Klick fügt bei allen ein"
        else:
            where = f"{student.display_name} ({self._correction_cursor + 1}/{len(self._correction_student_indices)}) – Klick fügt nur hier ein"
        self._correction_info_var.set(f"Ergebnisse | Seite {page_number} | {where}")
