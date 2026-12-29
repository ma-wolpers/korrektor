from __future__ import annotations

from collections.abc import Callable

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.main_window_correction_panel import MODULE_SELECTION
from korrektor.core.domain.annotation_move import clamp_into_box
from korrektor.core.domain.mark_factory import new_mark
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_transform import MARK_ROTATION_STEP_DEG, Orientation, flipped_horizontally, flipped_vertically, rotated
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.rendering.mark_renderer import validate_mark_text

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

        Its buttons only act on a selected mark, so they are disabled without one
        (`_refresh_selection_module`); the one info line says what is selected.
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
        info = widgets.Label(marker_controls, textvariable=self._correction_sync_info_var, style="Muted.TLabel")
        info.pack(anchor=ui.W, pady=(4, 0))
        self._attach_hover_help(info, label="Zwischenablage: Strg+C kopieren, Strg+X ausschneiden, Strg+V einfügen")
        self._refresh_selection_module()

    def _refresh_selection_module(self) -> None:
        """Enable the "Auswahl" buttons only while a mark is selected (called with every Sync-info refresh)."""
        state = "normal" if self._selected_correction_annotation() is not None else "disabled"
        for button in self._selection_buttons:
            button.configure(state=state)

    def _delete_selected_correction_annotation(self) -> bool:
        if self._current_exam is None or self._controller is None:
            return False
        annotation = self._selected_correction_annotation()
        if annotation is None:
            return False
        is_group = bool(annotation.sync_group_id)
        updated = self._controller.delete_annotation_immediate(
            exam=self._current_exam, annotation_id=annotation.annotation_id
        )
        if updated is None:
            return False
        self._current_exam = updated
        self._render_correction_annotations()
        if is_group:
            self._status_var.set("Sync-Gruppe gelöscht")
        else:
            self._status_var.set("Markierung gelöscht")
        return True

    def _resize_selected_correction_annotation(self, delta: float) -> None:
        if self._current_exam is None or self._controller is None:
            return
        annotation = self._selected_correction_annotation()
        if annotation is None:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Markierung auswählen.")
            return
        updated = self._controller.resize_annotation_immediate(
            exam=self._current_exam, annotation_id=annotation.annotation_id, delta=delta
        )
        if updated is None:
            return
        self._current_exam = updated
        self._render_correction_annotations()
        self._status_var.set("Markierungsgröße aktualisiert")

    def _reorient_selected_correction_annotation(
        self, change: Callable[[Orientation], Orientation], *, mirrors: bool
    ) -> None:
        """Rotate or mirror the selected mark (and its sync group) through `mark_transform`.

        Args:
            change: Maps the current orientation to the new one (``rotated``,
                ``flipped_horizontally``, ``flipped_vertically``).
            mirrors: ``True`` for the mirror buttons - refused for comments, which
                would turn into mirror writing.
        """
        if self._current_exam is None or self._controller is None:
            return
        annotation = self._selected_correction_annotation()
        if annotation is None:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Markierung auswählen.")
            return
        if mirrors and annotation.annotation_type == MarkKind.TEXT:
            messagebox.showinfo("Hinweis", "Kommentare lassen sich nicht spiegeln (das wäre Spiegelschrift).")
            return
        target = change(Orientation.of(annotation.rotation_deg, annotation.mirrored))
        updated = self._controller.set_annotation_orientation_immediate(
            exam=self._current_exam,
            annotation_id=annotation.annotation_id,
            rotation_deg=target.rotation_deg,
            mirrored=target.mirrored,
        )
        if updated is None:
            return
        self._current_exam = updated
        self._render_correction_annotations()
        mirror_text = ", gespiegelt" if target.mirrored else ""
        self._status_var.set(f"Markierungswinkel: {target.rotation_deg:.0f}°{mirror_text}")

    def _insert_current_comment_into_preview_center(self) -> None:
        """Place the typed comment as a text mark at the preview centre, or in the nearest crop.

        If the centre is on a header, a gap or beside the image, the comment
        goes to the nearest point of the nearest crop (`_nearest_segment_point`)
        instead of being silently dropped; without any crop (the person has
        no region for this task) a hint says so. Text between `$…$` is set as a
        formula (`mark_renderer`); if the `$` are unbalanced or a formula is invalid,
        a warning explains why before the comment is inserted literally.
        """
        if not self._correction_mode_active:
            return
        comment = self._correction_comment_var.get().strip()
        if not comment:
            messagebox.showinfo("Hinweis", "Bitte zuerst einen Kommentar eintragen.")
            return
        self._save_current_correction_comment()
        if self._correction_canvas is None:
            return
        problem = validate_mark_text(comment)
        if problem is not None:
            messagebox.showwarning(
                "Formel",
                f"{problem}\n\nDer Kommentar wird so eingefügt, wie er getippt ist (mit sichtbaren $).",
            )
        center_x = float(self._correction_canvas.canvasx(self._correction_canvas.winfo_width() / 2.0))
        center_y = float(self._correction_canvas.canvasy(self._correction_canvas.winfo_height() / 2.0))
        point = self._nearest_segment_point(center_x, center_y)
        if point is None:
            messagebox.showinfo("Hinweis", "Kommentar nicht eingefügt: Hier ist kein Ausschnitt, in den er gesetzt werden kann.")
            return
        # A failed save is already reported by the controller.
        if self._place_annotation_from_canvas(canvas_x=point[0], canvas_y=point[1], kind=MarkKind.TEXT, content=comment):
            self._status_var.set("Kommentar eingefügt")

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
        return annotation is not None and self._place_annotation(annotation)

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
        )

    def _place_annotation(self, annotation: PdfAnnotation) -> bool:
        """Add the finished mark to the exam, save it and select it."""
        if self._current_exam is None or self._controller is None:
            return False
        updated = self._controller.place_annotation_immediate(exam=self._current_exam, annotation=annotation)
        if updated is None:
            return False
        self._current_exam = updated
        self._mark_selection.select(annotation.annotation_id)
        self._render_correction_annotations()
        return True
