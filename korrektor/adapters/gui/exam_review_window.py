"""Window "Neue Seiten prüfen": every text and page of the scrambled exam before the originals are deleted.

Steps: first the texts that stay (a name found there is changed in the exam
itself, so stopping early costs nothing), then the pages as contact sheets
(`review_sheet`). "Originale löschen" opens only after the last step was shown.
Dragging over a page leaves that area white; `StagedExam.uncover_last` takes it
back.

The window opens at once and prepares the pages in slices (`SlicedRun`). It
grabs the input, so the exam cannot change meanwhile. Closing it in any way but
"Originale löschen" throws the new pages away and deletes nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from typing import Any

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.local_keys import PAGE_NEXT_KEY, PAGE_PREV_KEY, bind_popup_table
from korrektor.adapters.gui.pixmap_photo import photo_from_ppm
from korrektor.adapters.gui.retention_texts import review_texts
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.infrastructure.pdf.review_sheet import Tile, draw_sheet, sheets_of, tiles_of
from korrektor.infrastructure.repositories.exam_remainder import Progress, StagedExam

from bw_gui.contracts.pointer import DRAG_RESUME_MS, DragEvent
from bw_gui.dialogs import ScrollablePopupWindow
from bw_gui.files import FileServiceError
from bw_gui.runtime import bind_drag, on_resize, ui, widgets
from bw_gui.shortcuts import compose_hover_text
from bw_gui.theming import theme_canvas
from bw_gui.widgets import HoverTooltip, ScrollableFrame, ScrollableImagePreview

_TITLE = "Neue Seiten prüfen"
_PAPER = "#ffffff"
_LEAST_DRAG = 5
"""Pixels; anything smaller is a click."""
_TEXTS_HINT = "Diese Texte bleiben. Steht hier noch ein Name, brich ab und ändere ihn in der Klausur."
_PAGES_HINT = "Steht auf einer Seite noch ein Name? Mit der Maus darüberziehen, die Stelle wird weiß."


class ExamReview:
    """The review of one exam (see module docstring).

    Args:
        master: Main window.
        theme_key: Active theme.
        exam_name: Name of the original exam (title).
        steps: Prepares the pages (`ExamErasure.stage`).
        confirm: Deletes the originals; says whether it worked (it reports problems itself).
        discard: Throws the prepared pages away.
        on_closed: Called when the window is gone, with whether the originals were deleted.
        key_context: ``hsm_contract`` and ``on_dispatch`` for `bind_popup_table`.
    """

    def __init__(
        self,
        master,
        *,
        theme_key: str | None,
        exam_name: str,
        steps: Generator[Progress, None, StagedExam],
        confirm: Callable[[StagedExam], bool],
        discard: Callable[[StagedExam], None],
        on_closed: Callable[[bool], None],
        key_context: dict[str, Any],
    ) -> None:
        self._master, self._theme_key = master, theme_key
        self._confirm, self._discard, self._on_closed = confirm, discard, on_closed
        self.staged: StagedExam | None = None
        self._sheets: list = []
        self._step = self._furthest = 0
        self._tiles: list[Tile] = []
        self._drag_tile: Tile | None = None
        self._ended = False
        self.popup = ScrollablePopupWindow(
            master, title=f"{_TITLE}: {exam_name}", geometry="1080x860", minsize=(640, 420), theme_key=theme_key,
            scrollable=False, request_close_confirmation=self._cancel,
        )
        self.info_var, self.hint_var = ui.StringVar(value="Neue Seiten werden vorbereitet …"), ui.StringVar(value="")
        self._build()
        bind_popup_table(
            self.popup, self.next_button,
            (
                (PAGE_PREV_KEY, "page_prev", UiIntent.RETENTION_REVIEW_PREV, lambda: self.go(-1)),
                (PAGE_NEXT_KEY, "page_next", UiIntent.RETENTION_REVIEW_NEXT, lambda: self.go(1)),
            ),
            id_prefix="retention_review", alive=lambda: bool(self.popup.winfo_exists()), **key_context,
        )
        self._refresh_buttons()
        self._run = SlicedRun(self.popup, steps, on_progress=self._on_progress, on_done=self._on_ready, on_failed=self._on_failed)
        self.popup.after_idle(self._start)

    def _build(self) -> None:
        """Info on top, buttons at the bottom, texts or pages between them."""
        header = widgets.Frame(self.popup.content, padding=(12, 10, 12, 6))
        header.pack(side=ui.TOP, fill=ui.X)
        widgets.Label(header, textvariable=self.info_var, style="SectionTitle.TLabel").pack(anchor=ui.W)
        hint = widgets.Label(header, textvariable=self.hint_var, style="Muted.TLabel", justify=ui.LEFT)
        hint.pack(anchor=ui.W, fill=ui.X)
        on_resize(hint, lambda event: hint.configure(wraplength=max(200, event.width - 12)))
        footer = widgets.Frame(self.popup.content, padding=(12, 8))
        footer.pack(side=ui.BOTTOM, fill=ui.X)
        self.prev_button = widgets.Button(footer, text="◄", command=lambda: self.go(-1))
        self.next_button = widgets.Button(footer, text="►", command=lambda: self.go(1))
        self.undo_button = widgets.Button(footer, text="Abdeckung zurücknehmen", command=self.uncover)
        for button, tip, key in (
            (self.prev_button, "Zurück", PAGE_PREV_KEY), (self.next_button, "Weiter", PAGE_NEXT_KEY), (self.undo_button, "", None),
        ):
            button.pack(side=ui.LEFT, padx=(0, 8))
            if tip:
                HoverTooltip(button, compose_hover_text(tip, key), theme_key=self._theme_key)
        self.delete_button = widgets.Button(footer, text="Originale löschen", style="Dialog.Action.Primary.TButton", command=self.delete)
        self.delete_button.pack(side=ui.RIGHT)
        widgets.Button(footer, text="Abbrechen", style="Dialog.TButton", command=self.popup._request_close).pack(side=ui.RIGHT, padx=(0, 8))
        self._body = widgets.Frame(self.popup.content, padding=(12, 0))
        self._body.pack(side=ui.TOP, fill=ui.BOTH, expand=True)
        self.texts = ScrollableFrame(self._body)
        self.preview = ScrollableImagePreview(self._body, render=self._render)
        theme_canvas(self.preview.canvas, self._theme_key)
        self._cover = ui.Frame(self.preview.image_label, background=_PAPER, highlightthickness=1, highlightbackground="#d62828")
        bind_drag(
            self.preview.image_label, on_start=self._drag_start, on_move=self._drag_move, on_end=self._drag_end,
            on_cancel=lambda _reason: self._cover.place_forget(), threshold=_LEAST_DRAG, resume_within=DRAG_RESUME_MS,
        )

    # --- Preparing ----------------------------------------------------------

    def _start(self) -> None:
        """Begin once the window stands, unless it was closed at once."""
        if not self._ended:
            self._run.start()

    def _on_progress(self, progress: Progress) -> None:
        """Say how far the preparation is."""
        self.info_var.set(f"Neue Seiten werden vorbereitet: {progress[0]} von {progress[1]} Arbeiten …")

    def _on_failed(self, error: Exception) -> None:
        """Nothing was deleted: say why and close."""
        messagebox.showerror(_TITLE, f"Es wurde nichts gelöscht.\n\n{error}", parent=self.popup)
        self._close(deleted=False)

    def _on_ready(self, staged: StagedExam) -> None:
        """Show the first step."""
        self.staged = staged
        self._sheets = sheets_of(staged.pages())
        for heading, lines in review_texts(staged.result):
            widgets.Label(self.texts.content, text=heading, style="SectionTitle.TLabel").pack(anchor=ui.W, pady=(8, 2))
            for line in lines:
                widgets.Label(self.texts.content, text=line, justify=ui.LEFT, wraplength=960).pack(anchor=ui.W, pady=1)
        self._show_step()

    # --- Steps --------------------------------------------------------------

    def go(self, delta: int) -> None:
        """Go one step on or back; stops at both ends."""
        target = self._step + delta
        if self.staged is None or not 0 <= target <= len(self._sheets):
            return
        self._step = target
        self._show_step()

    def _show_step(self) -> None:
        """Show texts (step 0) or a sheet, and unlock deleting once the last one was reached."""
        self._furthest = max(self._furthest, self._step)
        shown, hidden = (self.preview, self.texts) if self._step else (self.texts, self.preview)
        hidden.pack_forget()
        shown.pack(fill=ui.BOTH, expand=True)
        total = f"{self._step + 1} von {len(self._sheets) + 1}"
        if self._step:
            self.popup.update_idletasks()  # the preview needs its width before the first drawing
            self.info_var.set(f"{total}: Bereich {self._area_label()}")
            self.hint_var.set(" ".join(filter(None, (_PAGES_HINT, self._missing_name_field()))))
            self.preview.refresh(scroll_to_top=True)
        else:
            self.info_var.set(f"{total}: Texte")
            self.hint_var.set(_TEXTS_HINT)
        self._refresh_buttons()

    def _area_label(self) -> str:
        """Tasks of the Bereich on the current sheet; Einzelseiten-Bereiche differ from person to person."""
        exam = self.staged.result.exam
        number = self._sheets[self._step - 1][0][1].page_number
        shared = next((region for region in exam.regions if region.page_number == number and not region.student_pdf), None)
        return ", ".join(shared.task_codes) or "ohne Aufgabe" if shared else "auf eigenen Seiten"

    def _missing_name_field(self) -> str:
        """Warn if nothing was left out automatically."""
        return "" if self.staged.source.name_region else "Für diese Klausur ist kein Namensfeld hinterlegt, sieh deshalb genau hin."

    def _refresh_buttons(self) -> None:
        """Lock what makes no sense now."""
        ready = self.staged is not None
        for button, enabled in (
            (self.prev_button, ready and self._step > 0),
            (self.next_button, ready and self._step < len(self._sheets)),
            (self.undo_button, ready and bool(self.staged.covered)),
            (self.delete_button, ready and self._furthest == len(self._sheets)),
        ):
            button.state(["!disabled" if enabled else "disabled"])

    def _render(self, width: int):
        """`ScrollableImagePreview` callback: the current sheet; a problem is shown instead of the hint."""
        if self.staged is None or not self._step:
            return None
        self._tiles, height = tiles_of(self._sheets[self._step - 1], width)
        background = tuple(value // 257 for value in self.preview.canvas.winfo_rgb(self.preview.canvas.cget("background")))
        try:
            picture = draw_sheet(self.staged.stage, self._tiles, width, height, background)
        except FileServiceError as error:
            self.hint_var.set(str(error))
            return None
        return photo_from_ppm(self.preview, picture)

    # --- Covering -----------------------------------------------------------

    def _drag_start(self, event: DragEvent) -> None:
        """Remember the page under the start of the drag."""
        x, y = self._drag_origin(event)
        self._drag_tile = next((tile for tile in self._tiles if tile.contains(x, y)), None)

    def _drag_origin(self, event: DragEvent) -> tuple[int, int]:
        """Start of the drag in pixels of the sheet."""
        return event.x - (event.x_root - event.start_x_root), event.y - (event.y_root - event.start_y_root)

    def _drag_area(self, event: DragEvent) -> tuple[int, int, int, int]:
        """The dragged rectangle within the page it started on."""
        return self._drag_tile.clipped(*self._drag_origin(event), event.x, event.y)

    def _drag_move(self, event: DragEvent) -> None:
        """Show the white area as it will be."""
        if self._drag_tile is not None:
            x0, y0, x1, y1 = self._drag_area(event)
            self._cover.place(x=x0, y=y0, width=max(1, x1 - x0), height=max(1, y1 - y0))

    def _drag_end(self, event: DragEvent) -> None:
        """Leave the area white in the new PDF."""
        self._cover.place_forget()
        tile = self._drag_tile
        if tile is None:
            return
        area = self._drag_area(event)
        self._drag_tile = None
        if min(area[2] - area[0], area[3] - area[1]) >= _LEAST_DRAG:
            self._change_pages(lambda: self.staged.cover(tile.pair, tile.page, tile.box_of(*area)))

    def uncover(self) -> None:
        """"Abdeckung zurücknehmen": the newest one, showing the sheet it was on."""
        if self.staged is None or not self.staged.covered:
            return
        page = self.staged.covered[-1][1]
        self._step = next(place for place, sheet in enumerate(self._sheets, start=1) if any(entry[1] is page for entry in sheet))
        self._change_pages(self.staged.uncover_last)

    def _change_pages(self, change: Callable[[], object]) -> None:
        """Change a new PDF and draw it again; after a failure picture and file may differ, so the review ends."""
        try:
            change()
        except (FileServiceError, ValueError) as error:
            self._on_failed(error)
            return
        self._show_changed_sheet()

    def _show_changed_sheet(self) -> None:
        """Draw the current sheet again without scrolling away."""
        self.preview.refresh()
        self._refresh_buttons()

    # --- End ----------------------------------------------------------------

    def delete(self) -> None:
        """"Originale löschen"."""
        if self.staged is None or self._furthest < len(self._sheets):
            return
        staged, self.staged = self.staged, None  # from here on closing must not discard anything
        self._close(deleted=self._confirm(staged))

    def _cancel(self) -> bool:
        """Before the window closes by Escape, "Abbrechen" or its cross: ask if work would be lost, then clean up."""
        if self._ended:
            return True
        covered = self.staged is not None and self.staged.covered
        if covered and not messagebox.askyesno(_TITLE, "Abbrechen? Die Abdeckungen gehen verloren, gelöscht wird nichts.", parent=self.popup):
            return False
        self._end(deleted=False)
        return True

    def _close(self, *, deleted: bool) -> None:
        """Close without a question."""
        self._end(deleted=deleted)
        self.popup._request_close()

    def _end(self, *, deleted: bool) -> None:
        """Stop the preparation, throw unused pages away and report back once the window is gone."""
        self._ended = True
        self._run.cancel()
        staged, self.staged = self.staged, None
        if staged is not None:
            self._discard(staged)
        self._master.after_idle(lambda: self._on_closed(deleted))
