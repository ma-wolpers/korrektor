"""How marks look: colour, size, and for texts the font and the light background.

One rule for all of them: what the user picks holds for every new mark **and** for the selected ones,
in one undo step. A text being typed is finished first and is then the selected one. (A−/A+ and the
grips change only what is selected.)

Colour and background have their place elsewhere on the bar; the place "Schrift" is built here. It
shows what the selected marks have, nothing where they differ, and without a selection what a
new mark gets.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import partial

from korrektor.adapters.gui.local_keys import ENTER, ESCAPE, bind_widget_keys
from korrektor.adapters.gui.mark_pictures import letters_png
from korrektor.adapters.gui.tool_bar_command import ToolBarCommand
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_labels import counted_marks
from korrektor.core.domain.mark_transform import MAX_MARK_SIZE_PT, MIN_MARK_SIZE_PT
from korrektor.core.domain.models import PdfAnnotation
from korrektor.core.domain.text_fonts import TEXT_FONTS, text_font_name
from korrektor.infrastructure.rendering.mark_fonts import has_text_font

from bw_gui.contracts.events import EventResult
from bw_gui.contracts.tool_bar import ToolItem, ToolSlot
from bw_gui.runtime import ui, widgets
from bw_gui.widgets import TileFace

FONT_SLOT = "font"
_FONT_CHOICE = "text_font"
_SIZE_CHOICE = "mark_size"
_SIZES_PT = (10.0, 12.0, 14.0, 18.0, 24.0, 36.0)
"""Sizes with a tile of their own; the field takes every other one."""


def _font_key(font: str) -> str:
    """Key of the font's tile on the bar."""
    return f"{_FONT_CHOICE}:{font}"


def _size_text(size_pt: float) -> str:
    """A size as one types it ("14", "10,5")."""
    return f"{size_pt:g}".replace(".", ",")


def _size_key(size_pt: float) -> str:
    """Key of the size's tile on the bar."""
    return f"{_SIZE_CHOICE}:{_size_text(size_pt)}"


def typed_size(text: str) -> float | None:
    """The size in points somebody typed; ``None`` for anything that is no size a mark can have."""
    try:
        size = float(text.strip().replace(",", "."))
    except ValueError:
        return None
    return size if MIN_MARK_SIZE_PT <= size <= MAX_MARK_SIZE_PT else None


class MainWindowCorrectionLookMixin:
    """What new marks look like, and giving the same look to the selected ones."""

    def _new_mark_look(self, kind: MarkKind) -> dict[str, object]:
        """The fields of `PdfAnnotation` a new mark of this kind gets."""
        look: dict[str, object] = {"color_hex": self._mark_color_hex, "font_size": self._default_annotation_font_size}
        if kind is MarkKind.TEXT:
            look |= {"text_paper": self._new_text_paper, "text_font": self._new_text_font}
        return look

    def _selected_texts(self) -> list[PdfAnnotation]:
        """The selected marks that are texts, inserted values included."""
        return [mark for mark in self._selected_correction_annotations() if mark.annotation_type == MarkKind.TEXT]

    def _give_look(self, marks: Sequence[PdfAnnotation], done: str, **look: object) -> None:
        """Give these marks new values of their fields in one undo step named ``done``; nothing happens if they have them already."""
        if self._current_exam is None or self._controller is None:
            return
        if all(getattr(mark, name) == value for mark in marks for name, value in look.items()):
            return
        description = f"{done}: {counted_marks(len(marks))}"
        updated = self._controller.restyle_annotations_immediate(
            exam=self._current_exam, annotation_ids=[mark.annotation_id for mark in marks], look=look, description=description
        )
        self._show_changed_marks(updated, description)

    # -- colour and light background -----------------------------------------------

    def _choose_mark_color(self, color_hex: str) -> None:
        """The user chose a colour."""
        self._show_mark_color(color_hex)
        self._leave_mark_text()
        self._give_look(self._selected_correction_annotations(), "Farbe geändert", color_hex=color_hex)

    def _on_text_paper_ticked(self, text_paper: bool) -> None:
        """The box "Heller Hintergrund"."""
        self._new_text_paper = text_paper
        self._leave_mark_text()
        self._give_look(self._selected_texts(), f"Heller Hintergrund {'an' if text_paper else 'aus'}", text_paper=text_paper)
        self._refresh_text_paper_box()

    def _refresh_text_paper_box(self) -> None:
        """Show what the selected texts have (partly = mixed); without one, what a new text gets."""
        states = {mark.text_paper for mark in self._selected_texts()} or {self._new_text_paper}
        self._text_paper_var.set(states == {True})
        if self._text_paper_box is not None and self._text_paper_box.winfo_exists():  # only while its drawer is open
            self._text_paper_box.set_mixed(len(states) == 2)

    # -- font and size ---------------------------------------------------------------

    def _font_commands(self) -> tuple[ToolBarCommand, ...]:
        """A tile for each font, showing itself, and for the usual sizes."""
        fonts = (
            ToolBarCommand(ToolItem(_font_key(key), name, choice=_FONT_CHOICE), partial(self._font_face, key), partial(self._choose_text_font, key))
            for key, name in TEXT_FONTS.items()
        )
        sizes = (
            ToolBarCommand(
                ToolItem(_size_key(size), f"{_size_text(size)} pt", choice=_SIZE_CHOICE), TileFace(text=_size_text(size)),
                partial(self._choose_mark_size, size),
            )
            for size in _SIZES_PT
        )
        return (*fonts, *sizes)

    def _font_slot(self) -> ToolSlot:
        """The place "Schrift". A click only opens the drawer, as with the colours."""
        return ToolSlot(FONT_SLOT, "Schrift und Größe", tuple(command.item for command in self._font_commands()), own_content=True, opens_only=True)

    def _font_face(self, key: str) -> TileFace:
        """Two letters in this font, in the current colour."""
        color = self._mark_color_hex
        return self._kept_picture(_font_key(key), color, lambda: letters_png("Aa", key, color))

    def _font_slot_face(self) -> TileFace:
        """The size; only the letters while marks of several sizes are selected."""
        size = self._mark_size_var.get()
        return TileFace(text=f"Aa {size}" if size else "Aa")

    def _fill_font_drawer(self, area: widgets.Frame) -> None:
        """The field for any other size."""
        row = widgets.Frame(area, style="Surface.TFrame")
        row.pack(anchor=ui.W, padx=4, pady=2)
        widgets.Label(row, text="Größe", style="Muted.TLabel").pack(side=ui.LEFT)
        entry = widgets.Entry(row, textvariable=self._mark_size_var, width=5)
        entry.pack(side=ui.LEFT, padx=4)
        widgets.Label(row, text="pt", style="Muted.TLabel").pack(side=ui.LEFT)
        self._attach_hover_help(entry, label="Größe neuer und ausgewählter Markierungen, Enter übernimmt")
        bind_widget_keys(
            entry, ((ENTER, "correction.size.commit", self._on_size_typed), (ESCAPE, "correction.size.escape", self._leave_size_field))
        )

    def _refresh_font_slot(self) -> None:
        """Bring the place "Schrift" in line with the selection and with what new marks get."""
        sizes = {mark.font_size for mark in self._selected_correction_annotations()} or {self._default_annotation_font_size}
        fonts = {mark.text_font for mark in self._selected_texts()} or {self._new_text_font}
        self._mark_size_var.set(_size_text(*sizes) if len(sizes) == 1 else "")
        self._show_chosen(_SIZE_CHOICE, {_size_key(size) for size in sizes})
        self._show_chosen(_FONT_CHOICE, {_font_key(font) for font in fonts})

    def _show_chosen(self, choice: str, keys: set[str]) -> None:
        """Highlight the one tile that applies; none if there are several or it has no tile."""
        offered = {item.key for item in self._tool_bar_model.slot(FONT_SLOT).items}
        if len(keys) == 1 and keys <= offered:
            self._tool_bar_model.select(*keys)
        else:
            self._tool_bar_model.deselect(choice)

    def _choose_text_font(self, font: str) -> None:
        """The user chose a font for texts; it is kept for the next start."""
        if not has_text_font(font):
            self._refresh_selection_commands()
            self._status_var.set(f"{text_font_name(font)} ist auf diesem Rechner nicht installiert")
            return
        self._new_text_font = font
        self._leave_mark_text()
        self._status_var.set(f"Schrift für Texte: {text_font_name(font)}")
        self._change_settings(default_annotation_text_font=font)
        self._give_look(self._selected_texts(), "Schrift geändert", text_font=font)
        self._refresh_selection_commands()

    def _choose_mark_size(self, size_pt: float) -> None:
        """The user chose a size; it is the setting "Standardgröße Markierungen"."""
        self._default_annotation_font_size = size_pt
        self._leave_mark_text()
        self._status_var.set(f"Größe neuer Markierungen: {_size_text(size_pt)} pt")
        self._change_settings(default_annotation_pdf_font_size=size_pt)
        self._give_look(self._selected_correction_annotations(), "Größe geändert", font_size=size_pt)
        self._refresh_selection_commands()

    def _on_size_typed(self, _event=None) -> EventResult:
        """Enter in the field: take the size, or say what is wrong and stay there."""
        size = typed_size(self._mark_size_var.get())
        if size is None:
            self._status_var.set(f"Bitte eine Größe von {MIN_MARK_SIZE_PT:g} bis {MAX_MARK_SIZE_PT:g} pt eingeben")
            return EventResult.HANDLED
        self._leave_size_field()
        self._choose_mark_size(size)
        return EventResult.HANDLED

    def _leave_size_field(self, _event=None) -> EventResult:
        """Out of the field without taking what was typed; the keys work on the page again."""
        self._tool_bar.close_drawer()
        self._correction_canvas.focus_set()
        self._refresh_selection_commands()
        return EventResult.HANDLED
