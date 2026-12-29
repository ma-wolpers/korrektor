"""Writing on the page: a new text where the user clicks, and changing a text with a double click.

The field itself is bw-gui's ``CanvasTextEditor`` (Enter = new line, Ctrl+Enter or a click
beside it = done, Escape = discard). Here a typed text becomes a mark: the letters stay where
they were typed, so the mark's centre moves when the text grows. Below the field the editor offers
texts already used in this exam (`suggested_texts`); picking one only fills the field. The first
of them also stand ready in the drawer "Text" and in the toolbox (`_ready_texts`).

An `OpenText` remembers its mark, crop and place. Finishing a text therefore never asks for the
current person or task - they may have changed already when the field closes.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial

from korrektor.adapters.gui.main_window_types import CorrectionSegment
from korrektor.adapters.gui.mark_gesture import Point
from korrektor.core.domain.annotation_move import clamp_into_box
from korrektor.core.domain.mark_colors import PAPER_COLOR
from korrektor.core.domain.mark_geometry import EM_PER_FONT_SIZE
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.models import PdfAnnotation
from korrektor.core.domain.text_suggestions import TextPlace, suggested_texts
from korrektor.infrastructure.rendering.mark_fonts import text_font_family
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle, text_line_start, validate_mark_text

from bw_gui.contracts.events import EventResult
from bw_gui.contracts.oriented_box import OrientedBox
from bw_gui.widgets import CanvasTextEditor, CanvasTextLook, Suggestion

_HALF_LINE_EM = 0.66
"""From the middle of a line to its top, so that a click lands in the middle of the first line."""

_SUGGESTION_CHARS = 60
"""So much of a text stands in the list; a longer one is shown whole beside it."""

_READY_TEXTS = 6
"""So many texts stand ready to be set with one click; the others come while typing."""


@dataclass(frozen=True, slots=True)
class OpenText:
    """A text being typed: its mark as it was at the opening, its crop, and where its first line begins (canvas)."""

    mark: PdfAnnotation
    segment: CorrectionSegment
    start: Point


class MainWindowCorrectionTextEditMixin:
    """The text field on the correction canvas (``_mark_text_editor``, at most one open)."""

    def _build_mark_text_editor(self) -> None:
        """Create the editor for the correction canvas (once, with the canvas)."""
        self._mark_text_editor = CanvasTextEditor(self._correction_canvas, after_close=self._after_mark_text)

    def _leave_mark_text(self) -> bool:
        """Finish an open text like a click beside it; ``True`` if one was open."""
        was_open = self._mark_text_editor.is_open
        self._mark_text_editor.leave()
        return was_open

    def _after_mark_text(self, _mark_id: object) -> None:
        """The field is gone: show the mark again, and keep the keys working if nothing else took the focus."""
        self._render_correction_annotations()
        if self.root.focus_get() in (None, self.root):
            self._correction_canvas.focus_set()

    # -- opening -----------------------------------------------------------------

    def _begin_new_text(self, canvas_x: float, canvas_y: float) -> bool:
        """Open an empty field whose first line is at the click; ``False`` beside every region."""
        opened = self._new_text_at(canvas_x, canvas_y)
        if opened is None:
            return False
        self._mark_selection.clear()
        self._open_mark_text(opened, original=None, finish=self._finish_new_text)
        return True

    def _set_ready_text(self, canvas_x: float, canvas_y: float, text: str) -> None:
        """Set ``text`` as if it had just been typed at the click; nothing happens beside every region."""
        opened = self._new_text_at(canvas_x, canvas_y)
        if opened is not None:
            self._finish_new_text(opened, text)

    def _new_text_at(self, canvas_x: float, canvas_y: float) -> OpenText | None:
        """A text without words whose first line is at the click; ``None`` beside every region."""
        mark = self._new_annotation_at(canvas_x, canvas_y, MarkKind.TEXT, "")
        if mark is None:
            return None
        segment = self._segment_for_annotation(mark)
        x, y = self._pdf_to_canvas_coords(mark.x, mark.y, segment)
        return OpenText(mark, segment, (x, y - _HALF_LINE_EM * _em_px(mark, segment)))

    def _on_correction_canvas_double(self, event):
        """Double click on a text: change it. Anything else stays a normal press."""
        if not self._correction_mode_active or self._supersymbol_filter_active:
            return None
        mark = self._annotation_by_id(self._mark_layer.mark_at(*self._correction_canvas_point(event)) or "")
        if mark is None or mark.annotation_type != MarkKind.TEXT:
            return None
        self._edit_mark_text(mark)
        return EventResult.HANDLED

    def _edit_mark_text(self, mark: PdfAnnotation) -> None:
        """Open the field over an existing text; an inserted value is refused, it follows the points."""
        if mark.live_value is not None:
            self._status_var.set("Eingefügte Werte lassen sich nicht umschreiben, sie folgen den Punkten. Löschen und neu einfügen geht.")
            return
        box, segment = self._mark_layer.box(mark.annotation_id), self._segment_for_annotation(mark)
        if box is None or segment is None:
            return
        start = box.to_page(*text_line_start(MarkStyle.of(mark), segment.scale))
        self._mark_selection.select(mark.annotation_id)
        self._open_mark_text(OpenText(mark, segment, start), original=mark.content, finish=self._finish_changed_text)

    def _open_mark_text(self, opened: OpenText, *, original: str | None, finish) -> None:
        """Put the field on the canvas; the mark's image and frame are hidden meanwhile (`_show_mark`)."""
        family, bold = text_font_family(opened.mark.text_font)
        look = CanvasTextLook(family, round(_em_px(opened.mark, opened.segment)), opened.mark.color_hex, PAPER_COLOR, bold=bold)
        self._mark_text_editor.open(
            opened.mark.annotation_id, (*opened.start, *opened.start), opened.mark.content, original=original, look=look,
            on_done=partial(finish, opened), suggest=partial(self._text_suggestions, opened.mark),
        )  # fmt: skip
        self._render_correction_annotations()
        self._status_var.set("Text: Strg+Enter oder ein Klick daneben übernimmt, Escape verwirft, ↓ wählt einen Vorschlag. Formeln zwischen zwei $.")

    def _text_suggestions(self, mark: PdfAnnotation, typed: str) -> list[Suggestion]:
        """Rows of the list below the field: texts of this exam that fit what is typed for ``mark``."""
        rows = []
        for text in self._exam_texts(TextPlace.of(mark), typed):
            label = one_line(text, _SUGGESTION_CHARS)
            rows.append(Suggestion(label, value=text, detail_text=text if label != text else ""))
        return rows

    def _exam_texts(self, place: TextPlace, typed: str = "") -> list[str]:
        """Texts of the open exam for this place, the most useful first (`suggested_texts`)."""
        exam = self._current_exam
        if exam is None:
            return []
        return suggested_texts(exam.pdf_annotations, place, typed, {student.pdf_filename for student in exam.students})

    def _ready_texts(self, limit: int = _READY_TEXTS) -> list[str]:
        """The most useful texts for the shown person and task, to be set without typing."""
        student, (task_code, _max_points) = self._current_correction_student(), self._selected_correction_task()
        if student is None or task_code is None:
            return []
        return self._exam_texts(TextPlace(task_code, student.pdf_filename))[:limit]

    # -- finishing ---------------------------------------------------------------

    def _finish_new_text(self, opened: OpenText, text: str) -> None:
        """Set the typed text as a new mark; nothing typed, nothing set."""
        if not text:
            self._status_var.set("Kein Text eingegeben")
            return
        x, y = self._typed_text_place(opened, text)
        opened.mark.content, (opened.mark.x, opened.mark.y) = text, clamp_into_box(x, y, opened.segment.clip_box)
        if self._add_marks([opened.mark], "Text gesetzt"):
            self._report_text("Text gesetzt", text)

    def _finish_changed_text(self, opened: OpenText, text: str) -> None:
        """Save a changed text; an emptied one is deleted."""
        mark_id = opened.mark.annotation_id
        if self._current_exam is None or self._controller is None or self._annotation_by_id(mark_id) is None:
            return
        if text:
            x, y = self._typed_text_place(opened, text)
            updated = self._controller.set_annotation_text_immediate(
                exam=self._current_exam, annotation_id=mark_id, text=text, shift=(x - opened.mark.x, y - opened.mark.y), box=opened.segment.clip_box
            )
        else:
            updated = self._controller.delete_annotations_immediate(exam=self._current_exam, annotation_ids=[mark_id], with_groups=True)
        if updated is None:
            return
        self._current_exam = updated
        self._render_correction_annotations()
        if text:
            self._report_text("Text geändert", text)
        else:
            self._status_var.set("Leerer Text gelöscht")

    def _typed_text_place(self, opened: OpenText, text: str) -> Point:
        """Anchor (PDF points) of the mark whose letters stand where they were typed."""
        u, v = text_line_start(replace(MarkStyle.of(opened.mark), content=text), opened.segment.scale)
        centre = OrientedBox(*opened.start, 0.0, 0.0, opened.mark.rotation_deg).to_page(-u, -v)
        return self._canvas_to_pdf_coords(*centre, opened.segment)

    def _report_text(self, done: str, text: str) -> None:
        """Status line after saving; names what is wrong with a formula, which then stands there as typed."""
        problem = validate_mark_text(text)
        self._status_var.set(done if problem is None else f"{done}, aber wörtlich mit den $: {problem}")


def one_line(text: str, chars: int) -> str:
    """The text on one line, cut off with an ellipsis if it is longer than ``chars``."""
    label = " ".join(text.split())
    return label if len(label) <= chars else label[: chars - 1].rstrip() + "…"


def _em_px(mark: PdfAnnotation, segment: CorrectionSegment) -> float:
    """Font size of a text in canvas pixels."""
    return mark.font_size * EM_PER_FONT_SIZE * segment.scale
