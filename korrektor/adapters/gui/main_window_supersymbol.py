from __future__ import annotations

from typing import Sequence

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.main_window_correction_panel import MODULE_SUPERSYMBOL
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.score_filter import filter_matching_student_ids

from bw_gui.runtime import on_combobox_select, ui, widgets
from korrektor.adapters.gui.main_window_supersymbol_criterion import MainWindowSupersymbolCriterionMixin
from korrektor.adapters.gui.main_window_supersymbol_scope import MainWindowSupersymbolScopeMixin

_NEEDS_SYMBOL = "Das Supersymbol setzt ein Symbol, keinen Text und keinen Freihandstrich. Bitte auf der Leiste neben der Seite eines wählen."


class MainWindowSupersymbolMixin(MainWindowSupersymbolScopeMixin, MainWindowSupersymbolCriterionMixin):
    """Supersymbol (Korrektur-Schritt 1): one symbol for every person who meets a condition.

    The condition is on the points of a task (or a sum), or on one expectation
    of the Abhakeliste ("Nach", `MainWindowSupersymbolCriterionMixin`).
    Inserting values (Punkte/Prozent/Note) is Schritt 2 (`main_window_correction_results.py`).
    """

    def _build_correction_view_form_supersymbol(self) -> None:
        """Module "Supersymbol (Filter)" (its title is the module's; collapsed by default)."""
        supersymbol_controls = widgets.Frame(self._correction_module(MODULE_SUPERSYMBOL), style="Surface.TFrame")
        supersymbol_controls.pack(fill=ui.X)
        self._supersymbol_controls_frame = supersymbol_controls

        supersymbol_row1 = widgets.Frame(supersymbol_controls, style="Surface.TFrame")
        supersymbol_row1.pack(fill=ui.X)
        widgets.Label(supersymbol_row1, text="Aufgabe(n)", style="Muted.TLabel").pack(side=ui.LEFT)
        self._supersymbol_scope_var = ui.StringVar(value="")
        self._supersymbol_scope_combo = widgets.Combobox(
            supersymbol_row1,
            textvariable=self._supersymbol_scope_var,
            state="readonly",
            width=26,
            values=(),
        )
        self._supersymbol_scope_combo.pack(side=ui.LEFT, padx=(8, 0))
        on_combobox_select(self._supersymbol_scope_combo, self._on_supersymbol_scope_changed)
        self._attach_hover_help(
            self._supersymbol_scope_combo,
            label="Punkte der aktuellen Teilaufgabe oder der ganzen Aufgabe (Summe aller ihrer Teilaufgaben in der Klausur)",
        )

        self._build_supersymbol_condition_rows(supersymbol_controls)  # "Nach" + condition

        supersymbol_row3 = widgets.Frame(supersymbol_controls, style="Surface.TFrame")
        supersymbol_row3.pack(fill=ui.X, pady=(6, 0))
        self._supersymbol_preview_button = widgets.Button(
            supersymbol_row3,
            text="Vorschau anzeigen",
            style="TButton",
            command=self._start_supersymbol_filter,
        )
        self._supersymbol_preview_button.pack(side=ui.LEFT)
        self._attach_hover_help(
            self._supersymbol_preview_button,
            label="Zeigt alle Personen, die die Bedingung erfüllen, überlagert an - Klick platziert das aktuell gewählte Markierungssymbol bei allen gleichzeitig",
        )
        self._supersymbol_cancel_button = widgets.Button(
            supersymbol_row3,
            text="Abbrechen",
            style="TButton",
            command=self._cancel_supersymbol_filter,
        )
        self._supersymbol_cancel_button.pack(side=ui.LEFT, padx=(8, 0))
        self._supersymbol_cancel_button.pack_forget()

        self._supersymbol_info_var = ui.StringVar(value="")
        widgets.Label(
            supersymbol_controls,
            textvariable=self._supersymbol_info_var,
            style="Muted.TLabel",
        ).pack(anchor=ui.W, pady=(4, 0))

    def _start_supersymbol_filter(self) -> None:
        """Validate the Supersymbol filter and show the matched-students Superseite.

        Only persons who have the page are matched. 0 matches is a hard stop (Invariant: there is no darstellbare
        Superseite to place a symbol on), not just a UX nicety.
        """
        if self._current_exam is None or self._controller is None:
            return
        if self._correction_tool.kind is not MarkKind.SYMBOL:
            messagebox.showinfo("Hinweis", _NEEDS_SYMBOL)
            return
        template = self._current_correction_template()
        if template is None:
            messagebox.showinfo("Hinweis", "Diese Aufgabe liegt nur in Einzelseiten-Bereichen – Supersymbol braucht einen Superseiten-Bereich.")
            return
        task_codes = self._resolve_supersymbol_task_codes(template)
        if not task_codes:
            messagebox.showinfo("Hinweis", "Bitte eine Aufgabe oder 'Summe aller Aufgaben' wählen.")
            return
        condition = self._supersymbol_condition(task_codes)  # points, or one expectation ("Nach")
        if condition is None:
            return
        matching = set(filter_matching_student_ids(*condition))
        matched_students = [s for s in self._current_exam.students if s.student_id in matching and s.has_page(template.page_number)]
        if not matched_students:
            messagebox.showerror(
                "Kein Treffer",
                f"Niemand mit Seite {template.page_number} im Scan erfüllt diese Bedingung - das Supersymbol kann so nicht platziert werden."
                if matching
                else "Kein(e) Schüler:in erfüllt diese Bedingung - das Supersymbol kann so nicht platziert werden.",
            )
            return
        matched_ids = [student.student_id for student in matched_students]
        self._supersymbol_filter_active = True
        self._supersymbol_matched_student_ids = matched_ids
        self._supersymbol_preview_button.configure(state="disabled")
        self._supersymbol_cancel_button.pack(side=ui.LEFT, padx=(8, 0))
        self._show_supersymbol_matches()
        self._supersymbol_info_var.set(
            f"{len(matched_ids)} Treffer - Klick auf die Vorschau platziert '{self._correction_tool.label}' bei allen gleichzeitig."
        )

    def _show_supersymbol_matches(self) -> None:
        """Draw the Superseite of the matched persons (at the start of the preview, and when the canvas got another width)."""
        template = self._current_correction_template()
        if template is not None and self._current_exam is not None:
            matched = [student for student in self._current_exam.students if student.student_id in self._supersymbol_matched_student_ids]
            self._render_supersymbol_filtered_page(students=matched, page_number=template.page_number)

    def _cancel_supersymbol_filter(self) -> None:
        """Leave an active Supersymbol preview and show the normal correction view again (no-op otherwise)."""
        if not self._supersymbol_filter_active:
            return
        self._supersymbol_filter_active = False
        self._supersymbol_matched_student_ids = []
        self._supersymbol_preview_button.configure(state="normal")
        self._supersymbol_cancel_button.pack_forget()
        self._supersymbol_info_var.set("")
        self._render_correction_preview()

    def _render_supersymbol_filtered_page(self, *, students: Sequence[StudentExam], page_number: int) -> int:
        """Render the Supersymbol filtered Superseite onto the correction canvas.

        Full page: installs a single correction segment covering the whole
        reference page (origin 0,0), so `_canvas_to_pdf_coords` yields
        absolute PDF coordinates for every matched person alike.
        """
        built = self._build_superposed_pixmap(students=students, page_number=page_number, scale_for=self._correction_scale)
        self._clear_correction_canvas()
        if built is None:
            self._show_correction_notice("Supersymbol: keine Seite der Treffer lässt sich darstellen")
            return 0
        pixmap, reference_rect, source_count = built

        scale = pixmap.width / max(reference_rect.width, 1.0)
        clip_box = (0.0, 0.0, float(reference_rect.width), float(reference_rect.height))
        template = self._current_correction_template()
        self._install_single_segment(
            region_id=template.region_id if template is not None else "",
            page_number=page_number,
            clip_box=clip_box,
            scale=scale,
            height=float(pixmap.height),
        )
        self._show_page_image(pixmap)
        self._correction_canvas.configure(scrollregion=(0, 0, pixmap.width, pixmap.height))
        self._show_correction_notice(f"Supersymbol-Vorschau | Seite {page_number} | Treffer: {source_count}")
        return source_count

    def _apply_supersymbol_at_canvas_position(self, canvas_x: float, canvas_y: float) -> None:
        """Place the current marker symbol for every matched student at the clicked position."""
        if self._current_exam is None or self._controller is None:
            return
        template = self._current_correction_template()
        if template is None:
            return
        pdf_pos = self._canvas_to_pdf_coords(canvas_x, canvas_y)
        if pdf_pos is None:
            return
        tool = self._correction_tool
        if tool.kind is not MarkKind.SYMBOL:  # chosen while the preview was open
            self._status_var.set(_NEEDS_SYMBOL)
            return
        updated = self._controller.apply_super_symbol_immediate(
            exam=self._current_exam,
            region_id=template.region_id,
            page_number=template.page_number,
            matched_student_ids=self._supersymbol_matched_student_ids,
            content=tool.content,
            color_hex=self._mark_color_hex,
            font_size=self._default_annotation_font_size,
            x=pdf_pos[0],
            y=pdf_pos[1],
        )
        if updated is None:
            return
        self._current_exam = updated
        self._cancel_supersymbol_filter()
