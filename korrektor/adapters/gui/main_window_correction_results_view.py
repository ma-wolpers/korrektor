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

from korrektor.adapters.gui.page_origin_texts import new_for_text, with_sign
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_origin import new_places
from korrektor.infrastructure.pdf.student_page import student_page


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
        single view with "(fehlt)" where the person's scan lacks it, and with a dot
        where the page came with a Nachscan (`with_sign`).
        """
        if not self._correction_in_results_step():
            return []
        students = self._results_correction_students()
        superpage, shown = self._results_superpage_var.get(), self._current_correction_student()
        new = new_places(self._current_exam, shown) if shown is not None and not superpage else ()
        items: list[tuple[Hashable, str]] = []
        for page in range(1, max(self._results_page_limit(), 1) + 1):
            having = sum(1 for student in students if student.has_page(page))
            suffix = f" ({having} von {len(students)})" if superpage and having < len(students) else ""
            if not superpage and shown is not None and not shown.has_page(page):
                suffix = " (fehlt)"
            items.append((page, with_sign(f"Seite {page}{suffix}", page in new)))
        return items

    def _go_to_results_page(self, page: int) -> None:
        """Show ``page`` (clamped by the render) and update the dropdowns."""
        if not self._correction_in_results_step():
            return
        self._results_page = page
        self._mark_selection.clear()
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
        self._clear_correction_canvas()
        student = self._current_correction_student()
        if self._current_exam is None or student is None:
            self._show_correction_notice("Keine Daten")
            return
        self._results_page = max(1, min(self._results_page, self._results_page_limit()))
        page_number = self._results_page
        superpage = self._results_superpage_var.get()
        targets = self._results_target_students()
        try:
            if superpage:
                built = self._build_superposed_pixmap(students=targets, page_number=page_number, scale_for=self._correction_scale)
                if built is None:
                    raise ValueError(f"Seite {page_number} lässt sich nicht darstellen")
                pix, rect = built[0], built[1]
            else:
                page = student_page(self._correction_document(student.pdf_filename), student, page_number)
                rect = page.rect
                zoom = self._correction_scale(rect.width)
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, annots=False)
        except Exception as exc:
            self._show_correction_notice(f"Fehler beim Zeichnen der Seite: {exc}")
            return
        self._show_page_image(pix)
        canvas.configure(scrollregion=(0, 0, pix.width, pix.height))
        self._install_single_segment(
            region_id="", page_number=page_number, clip_box=(0.0, 0.0, rect.width, rect.height),
            scale=pix.width / max(rect.width, 1.0), height=float(pix.height), holds_page_marks=True,
        )
        self._render_correction_annotations()
        if superpage:
            count = "einer Person" if len(targets) == 1 else f"allen {len(targets)} Personen"
            new = new_for_text(sum(page_number in new_places(self._current_exam, item) for item in targets))
            self._show_correction_notice(f"Superseite: Ein Klick fügt den Wert bei {count} mit Seite {page_number} ein." + (f" · {new}" if new else ""))
        else:
            self._show_correction_notice(f"Ein Klick fügt den Wert nur bei {student.display_name} ein.")
