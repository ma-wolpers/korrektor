from __future__ import annotations

from collections.abc import Callable

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.main_window_correction_panel import MODULE_SELECTION
from korrektor.core.domain.annotation_move import clamp_into_box
from korrektor.core.domain.mark_factory import new_mark
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_labels import counted_marks
from korrektor.core.domain.mark_symbols import is_highlight
from korrektor.core.domain.mark_transform import MARK_ROTATION_STEP_DEG, Orientation, flipped_horizontally, flipped_vertically, rotated
from korrektor.core.domain.models import ExamProject, PdfAnnotation

from bw_gui.runtime import ui, widgets
from bw_gui.theming import set_button_icon
from bw_gui.widgets import FlowFrame


class MainWindowCorrectionMarkersTransformMixin:
    """Groesse/Rotation/Loeschen/Platzieren einzelner Korrektur-Annotationen.

    Ausgelagert aus `main_window_correction_markers_clipboard.py`
    (Meilenstein 0.3 der Korrektor-Wunschliste), das mit 343 Zeilen
    ausfuehrbarem Code ueber der projektweiten ~300-Zeilen-Konvention lag
    (siehe `docs/ARCHITEKTUR.md` "Datei-Organisation"). Jede Mutation hier
    persistiert sofort ueber die passende `UiIntentControllerAnnotationsMixin`-
    Methode statt nur `self._current_exam` in-memory zu aendern.
    """

    def _build_correction_view_form_markers_transform(self) -> None:
        """Module "Auswahl": size, rotation, mirroring, Durchdrücken/Entkoppeln and the Sync state of the selected mark.

        Its buttons only act on selected marks, so they are disabled without one, the last two
        also with several (`_refresh_selection_module`); the one info line says what is selected.
        """
        marker_controls = self._correction_module(MODULE_SELECTION)
        row = FlowFrame(marker_controls, gap_x=4, gap_y=4, style="Surface.TFrame")
        row.pack(fill=ui.X)
        step = MARK_ROTATION_STEP_DEG
        # (text, icon, tooltip, command). The icon replaces the text on screen
        # (bw-gui ICON_CONTRACT: ↺ ↻ ↕ are missing from Segoe UI); the text stays the
        # button's name in code and tests, the tooltip names it for the user.
        specs = (
            ("A-", None, "Ausgewählte Markierung verkleinern", lambda: self._resize_selected_correction_annotation(-2.0)),
            ("A+", None, "Ausgewählte Markierung vergrößern", lambda: self._resize_selected_correction_annotation(2.0)),
            ("↺", "rotate_left", f"Ausgewählte Markierung um {step:g}° nach links drehen", lambda: self._reorient_selected_correction_annotation(lambda o: rotated(o, step), mirrors=False)),
            ("↻", "rotate_right", f"Ausgewählte Markierung um {step:g}° nach rechts drehen", lambda: self._reorient_selected_correction_annotation(lambda o: rotated(o, -step), mirrors=False)),
            ("↔", "flip_horizontal", "Ausgewähltes Symbol horizontal spiegeln (links/rechts tauschen)", lambda: self._reorient_selected_correction_annotation(flipped_horizontally, mirrors=True)),
            ("↕", "flip_vertical", "Ausgewähltes Symbol vertikal spiegeln (oben/unten tauschen)", lambda: self._reorient_selected_correction_annotation(flipped_vertically, mirrors=True)),
            ("Durchdrücken", None, "Auswahl auf alle Personen spiegeln oder wieder lokal machen", self._toggle_selected_annotation_sync),
            ("Entkoppeln", None, "Nur dieses Symbol aus der Sync-Gruppe lösen - bei allen anderen Personen bleibt es gesynct", self._detach_selected_annotation_from_sync),
        )
        self._selection_buttons: list[widgets.Button] = []
        for text, icon, label, command in specs:
            button = row.add(widgets.Button(
                row, text=text, style="TButton", width=4 if len(text) <= 2 else None, command=command, takefocus=False
            ))
            if icon is not None:
                set_button_icon(button, icon)
            self._attach_hover_help(button, label=label)
            self._selection_buttons.append(button)
        self._single_selection_buttons = self._selection_buttons[-2:]
        info = widgets.Label(marker_controls, textvariable=self._correction_sync_info_var, style="Muted.TLabel")
        info.pack(anchor=ui.W, pady=(4, 0))
        self._attach_hover_help(info, label=(
            "Mehrere auswählen: Umschalt+Klick, oder auf freier Stelle mit Umschalt einen Rahmen ziehen. "
            "Strg+C kopieren, Strg+X ausschneiden, Strg+V einfügen, Strg+D duplizieren, Strg+Ziehen zieht eine Kopie heraus"
        ))
        self._refresh_selection_module()

    def _refresh_selection_module(self) -> None:
        """Bring the "Auswahl" buttons and the background box in line with the selection (called with every Sync-info refresh).

        The buttons are enabled only while marks are selected and none is being rewritten.
        """
        count = 0 if self._mark_text_editor.is_open else len(self._selected_correction_annotations())
        for button in self._selection_buttons:
            usable = count == 1 if button in self._single_selection_buttons else count > 0
            button.configure(state="normal" if usable else "disabled")
        self._refresh_text_paper_box()

    def _marks_to_change(self) -> list[PdfAnnotation]:
        """The selected marks for a command; without any the user is told to select one."""
        if self._current_exam is None or self._controller is None:
            return []
        marks = self._selected_correction_annotations()
        if not marks:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Markierung auswählen.")
        return marks

    def _show_changed_marks(self, updated: ExamProject | None, status: str) -> bool:
        """Take over the saved exam, show it and report ``status``; ``False`` if nothing was saved (``None``)."""
        if updated is None:
            return False
        self._current_exam = updated
        self._render_correction_annotations()
        self._status_var.set(status)
        return True

    def _delete_selected_correction_annotation(self) -> bool:
        """Delete the selected marks, with their copies on other persons' pages; ``False`` if there is nothing to delete."""
        marks = self._selected_correction_annotations()
        if not marks or self._current_exam is None or self._controller is None:
            return False
        updated = self._controller.delete_annotations_immediate(
            exam=self._current_exam, annotation_ids=[mark.annotation_id for mark in marks], with_groups=True
        )
        status = f"{counted_marks(len(marks))} gelöscht"
        if any(mark.sync_group_id for mark in marks):
            status = "Sync-Gruppe gelöscht" if len(marks) == 1 else f"{status}, durchgedrückte bei allen Personen"
        return self._show_changed_marks(updated, status)

    def _resize_selected_correction_annotation(self, delta: float) -> None:
        """Make the selected marks larger or smaller (lines and shapes: thicker or thinner); a highlighter has no line."""
        selected = self._marks_to_change()
        marks = [mark for mark in selected if not is_highlight(mark.annotation_type, mark.content)]
        if not marks:
            if selected:
                self._status_var.set("Textmarker: Breite und Höhe an Ecken und Kanten ziehen")
            return
        updated = self._controller.resize_annotations_immediate(
            exam=self._current_exam, annotation_ids=[mark.annotation_id for mark in marks], delta=delta
        )
        without = "" if len(marks) == len(selected) else ", Textmarker nicht (die zieht man an Ecken und Kanten)"
        self._show_changed_marks(updated, f"Größe geändert: {counted_marks(len(marks))}{without}")

    def _reorient_selected_correction_annotation(
        self, change: Callable[[Orientation], Orientation], *, mirrors: bool
    ) -> None:
        """Rotate or mirror the selected marks (and their sync groups), each around its own centre, through `mark_transform`.

        Args:
            change: Maps the current orientation to the new one (``rotated``,
                ``flipped_horizontally``, ``flipped_vertically``).
            mirrors: ``True`` for the mirror buttons - refused for texts, which
                would turn into mirror writing.
        """
        selected = self._marks_to_change()
        marks = [mark for mark in selected if not (mirrors and mark.annotation_type == MarkKind.TEXT)]
        if not marks:
            if selected:
                messagebox.showinfo("Hinweis", "Kommentare lassen sich nicht spiegeln (das wäre Spiegelschrift).")
            return
        target = change(Orientation.of(marks[0].rotation_deg, marks[0].mirrored))
        updated = self._controller.reorient_annotations_immediate(
            exam=self._current_exam, annotation_ids=[mark.annotation_id for mark in marks], change=change
        )
        if len(marks) == 1:
            status = f"Markierungswinkel: {target.rotation_deg:.0f}°{', gespiegelt' if target.mirrored else ''}"
        else:
            status = f"{counted_marks(len(marks))} {'gespiegelt' if mirrors else 'gedreht'}"
        self._show_changed_marks(updated, status + ("" if len(marks) == len(selected) else ", Texte nicht (das wäre Spiegelschrift)"))

    def _place_annotation_from_canvas(
        self,
        *,
        canvas_x: float,
        canvas_y: float,
        kind: MarkKind,
        content: str,
    ) -> bool:
        """Place a new correction mark at the clicked canvas position and persist it immediately."""
        annotation = self._new_annotation_at(canvas_x, canvas_y, kind, content)
        return annotation is not None and self._add_marks([annotation], "Markierung gesetzt")

    def _new_annotation_at(self, canvas_x: float, canvas_y: float, kind: MarkKind, content: str) -> PdfAnnotation | None:
        """A new mark for a canvas position in the current colour and size, not yet part of the exam; ``None`` beside every region.

        The point is clamped into the segment's crop (`clamp_into_box`): a
        click beside a narrow image (same height, but right of it) would
        otherwise create a mark outside its region - drawn on no crop and
        skipped by the PDF export (see `korrektor.core.domain.annotation_move`).
        """
        student = self._current_correction_student()
        segment = self._segment_at(canvas_y)
        if self._current_exam is None or student is None or segment is None or not segment.region_id:
            return None
        pdf_pos = self._canvas_to_pdf_coords(canvas_x, canvas_y, segment)
        if pdf_pos is None:
            return None
        pdf_pos = clamp_into_box(pdf_pos[0], pdf_pos[1], segment.clip_box)

        task_code, _max_points = self._selected_correction_task()
        return new_mark(
            kind,
            content,
            student_pdf=student.pdf_filename,
            page_number=segment.page_number,
            color_hex=self._current_marker_color_hex(),
            x=pdf_pos[0],
            y=pdf_pos[1],
            task_code=task_code or "",
            region_id=segment.region_id,
            font_size=self._default_annotation_font_size,
            text_paper=self._new_text_paper and kind is MarkKind.TEXT,
        )

    def _add_marks(self, annotations: list[PdfAnnotation], description: str, *, select: bool = True) -> bool:
        """Add finished marks to the exam and save them; then they are selected, or nothing is.

        ``description`` names the undo step and stands in the status line.
        """
        if self._current_exam is None or self._controller is None:
            return False
        updated = self._controller.place_annotations_immediate(exam=self._current_exam, annotations=annotations, description=description)
        if updated is not None:
            self._mark_selection.select(*(mark.annotation_id for mark in annotations if select))
        return self._show_changed_marks(updated, description)
