from __future__ import annotations

from korrektor.adapters.gui.mark_layer import MarkLayer
from korrektor.core.domain.mark_colors import MARK_COLORS, mark_color, mark_color_name
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_labels import counted_marks
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.pointer import Button
from bw_gui.runtime import bind_click, bind_drag, bind_wheel, ui, widgets
from bw_gui.theming import theme_canvas
from bw_gui.widgets import TransformFrame


class MainWindowCorrectionMarkersMixin:
    """The correction canvas with its right column, and the colour of marks and the background of texts."""

    def _build_correction_view_canvas(self) -> None:
        """Canvas (left) and module column (right) of the correction view."""
        correction_split = widgets.PanedWindow(self._correction_view, orient=ui.HORIZONTAL)
        correction_split.pack(fill=ui.BOTH, expand=True)

        correction_canvas_panel = widgets.Frame(correction_split, style="Surface.TFrame", padding=(0, 0, 8, 0))
        # The right column is a bw-gui ModulePanel (`main_window_correction_panel.py`):
        # modules the user arranges below each other, side by side or as tabs; the
        # whole column scrolls (one ScrollableFrame inside), modules never on their own.
        # Every form builder targets its module's content (`_correction_module`).
        correction_split.add(correction_canvas_panel, weight=3)
        correction_split.add(self._build_correction_panel(correction_split), weight=2)

        self._correction_canvas = ui.Canvas(correction_canvas_panel, width=520, height=360)
        theme_canvas(self._correction_canvas, self._tooltip_theme_key)
        self._correction_canvas.pack(fill=ui.BOTH, expand=True)
        self._mark_layer = MarkLayer(self._correction_canvas)
        self._mark_frame = TransformFrame(self._correction_canvas)
        self._build_mark_text_editor()
        bind_wheel(self._correction_canvas, self._on_correction_mousewheel)
        # Press = select/place (threshold 0), move = live drag, release = commit. A drag
        # aborted by focus loss commits like a release, so the live-moved position and
        # the persisted state never diverge.
        bind_drag(
            self._correction_canvas,
            on_start=self._on_correction_canvas_press,
            on_move=self._on_correction_canvas_drag,
            on_end=self._on_correction_canvas_release,
            on_cancel=self._on_correction_canvas_cancel,
            cancel_on_escape=True,
            on_double=self._on_correction_canvas_double,
        )
        bind_click(self._correction_canvas, self._on_correction_canvas_menu, button=Button.SECONDARY)

    def _on_correction_marker_color_changed(self, _event: object) -> None:
        """A colour was chosen: use it for new marks and give it to the selected ones."""
        color_hex = mark_color(self._correction_marker_color_name_var.get())
        self._correction_marker_color_name_var.set(mark_color_name(color_hex))
        self._refresh_marker_palette_icons()

        marks = self._selected_correction_annotations()
        if not marks or self._current_exam is None or self._controller is None:
            return
        updated = self._controller.recolor_annotations_immediate(
            exam=self._current_exam, annotation_ids=[mark.annotation_id for mark in marks], color_hex=color_hex
        )
        self._show_changed_marks(updated, f"Farbe geändert: {counted_marks(len(marks))}")

    def _on_text_paper_ticked(self, text_paper: bool) -> None:
        """The box "Heller Hintergrund": for new texts from now on, and for the selected ones."""
        self._new_text_paper = text_paper
        self._leave_mark_text()  # a text being typed is finished first and is then the selected one
        texts = self._selected_texts()
        updated = None
        if texts and self._current_exam is not None and self._controller is not None:
            updated = self._controller.paper_texts_immediate(
                exam=self._current_exam, annotation_ids=[mark.annotation_id for mark in texts], text_paper=text_paper
            )
        if not self._show_changed_marks(updated, f"Heller Hintergrund {'an' if text_paper else 'aus'}: {counted_marks(len(texts))}"):
            self._refresh_text_paper_box()

    def _refresh_text_paper_box(self) -> None:
        """Show what the selected texts have (partly = mixed); without one, what a new text gets."""
        states = {mark.text_paper for mark in self._selected_texts()} or {self._new_text_paper}
        self._text_paper_var.set(states == {True})
        self._text_paper_box.set_mixed(len(states) == 2)

    def _selected_texts(self) -> list[PdfAnnotation]:
        """The selected marks that are texts, inserted values included."""
        return [mark for mark in self._selected_correction_annotations() if mark.annotation_type == MarkKind.TEXT]

    def _current_marker_color_hex(self) -> str:
        """The colour new marks get: the chosen one, else the default of the settings."""
        return MARK_COLORS.get(self._correction_marker_color_name_var.get(), self._default_annotation_color_hex)
