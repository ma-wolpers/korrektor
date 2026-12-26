from __future__ import annotations

from uuid import uuid4

from korrektor.adapters.gui.canvas_zoom import handle_canvas_wheel
from korrektor.adapters.gui.main_window_types import DraftRegion
from korrektor.adapters.gui.region_click_band import draw_click_band

from bw_gui.runtime import bind_canvas_item, bind_drag, bind_wheel, ui, widgets
from bw_gui.theming import theme_canvas
from bw_gui.widgets import ScrollableFrame


class MainWindowReadingCanvasMixin:
    def _build_reading_view_canvas(self) -> None:
        self._reading_split = widgets.PanedWindow(self._reading_view, orient=ui.HORIZONTAL)
        self._reading_split.pack(fill=ui.BOTH, expand=True, pady=(10, 0))

        canvas_panel = widgets.Frame(self._reading_split, style="Surface.TFrame", padding=(0, 0, 8, 0))
        # ScrollableFrame (bw-gui scroll SSOT, see bw-gui/docs/SCROLLABILITY_CONTRACT.md):
        # same rationale as the Korrekturmodus form panel
        # (main_window_correction_markers.py) - this pane hosts the
        # Regionen-Editor across Einlesemodus/Extraseiten/Namenmodus and
        # can outgrow its available height with many regions/tasks.
        self._reading_editor_panel = ScrollableFrame(self._reading_split, style="Surface.TFrame", padding=(8, 0, 0, 0))
        self._reading_split.add(canvas_panel, weight=3)
        self._reading_split.add(self._reading_editor_panel, weight=2)

        canvas_container = widgets.Frame(canvas_panel, style="Surface.TFrame")
        canvas_container.pack(fill=ui.BOTH, expand=True)

        canvas_scroll_x = widgets.Scrollbar(canvas_container, orient=ui.HORIZONTAL)
        canvas_scroll_y = widgets.Scrollbar(canvas_container, orient=ui.VERTICAL)

        self._reading_canvas = ui.Canvas(
            canvas_container,
            width=520,
            height=360,
            xscrollcommand=canvas_scroll_x.set,
            yscrollcommand=canvas_scroll_y.set,
        )
        canvas_scroll_x.config(command=self._reading_canvas.xview)
        canvas_scroll_y.config(command=self._reading_canvas.yview)
        theme_canvas(self._reading_canvas, self._tooltip_theme_key)

        canvas_scroll_x.pack(side=ui.BOTTOM, fill=ui.X)
        canvas_scroll_y.pack(side=ui.RIGHT, fill=ui.Y)
        self._reading_canvas.pack(side=ui.LEFT, fill=ui.BOTH, expand=True)
        bind_drag(
            self._reading_canvas,
            on_start=self._on_canvas_press,
            on_move=self._on_canvas_drag,
            on_end=self._on_canvas_release,
            on_cancel=self._on_canvas_drag_cancel,
        )
        bind_wheel(self._reading_canvas, self._on_canvas_mousewheel)
        # Regions and drafts carry the shared "region" tag (grey Superseiten only "superseite"):
        # one stable hook instead of a tag_bind per redrawn rectangle id.
        bind_canvas_item(self._reading_canvas, "region", on_click=self._on_canvas_region_click)

    def _refresh_page_regions(self) -> None:
        """Regions, drafts or the selection changed, the page did not: redraw the frames (Schritt 2 also its state line).

        The page image stays. Rendering it again costs seconds for the
        Superseite of a big class (every scan is decoded), so only a changed
        page, zoom level or PDF goes through `_rerender_active_page`.
        """
        self._redraw_region_frames()
        if self._extra_mode_active:
            self._refresh_extra_page_state()

    def _redraw_region_frames(self) -> None:
        """Draw the regions of the shown page plus open drafts, replacing the frames drawn before.

        Schritt 1: Superseiten-Bereiche (editable). Schritt 2: the student's
        Einzelseiten-Bereiche (editable) and - when the page also carries
        Superseiten-Bereiche - those in grey, not selectable, so it is
        visible where they lie. (The name field lives in the naming window.)
        """
        self._reading_canvas.delete("region")
        self._reading_canvas.delete("superseite")
        context = self._current_canvas_context()
        if context is None or self._canvas_image_id is None:
            return
        student, page_number = context
        step2 = self._extra_mode_active
        for region in self._current_exam.regions:
            if region.page_number != page_number:
                continue
            if region.student_pdf and (not step2 or region.student_pdf != student.pdf_filename):
                continue
            coords = self._box_to_canvas((region.box.x0, region.box.y0, region.box.x1, region.box.y1))
            if step2 and not region.student_pdf:
                self._reading_canvas.create_rectangle(*coords, outline="#9ca3af", dash=(3, 3), width=2, tags=("superseite",))
                label = region.assigned_area_codes[0] if region.assigned_area_codes else ""
                self._reading_canvas.create_text(
                    coords[0] + 4, coords[1] + 4, anchor=ui.NW, text=f"{label} (Superseite)", fill="#6b7280", tags=("superseite",)
                )
                continue
            is_selected = self._selected_region_kind == "region" and region.region_id == self._selected_region_id
            self._draw_selectable_frame(coords, color="#0b8f59", selected=is_selected, tag=f"region:{region.region_id}")

        for draft in self._draft_regions.values():
            if draft.page_number != page_number or draft.student_pdf != (student.pdf_filename if step2 else ""):
                continue
            is_selected = self._selected_region_kind == "draft" and draft.draft_id == self._selected_region_id
            self._draw_selectable_frame(
                self._box_to_canvas(draft.box), color="#1f6feb", selected=is_selected, tag=f"draft:{draft.draft_id}", dash=(4, 2)
            )

    def _box_to_canvas(self, box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        """A box in PDF points as canvas pixels of the shown page."""
        x0, y0, x1, y1 = box
        return x0 / self._x_factor, y0 / self._y_factor, x1 / self._x_factor, y1 / self._y_factor

    def _draw_selectable_frame(self, coords, *, color: str, selected: bool, tag: str, dash: tuple[int, int] | None = None) -> None:
        """One clickable frame (region or draft): the 1 cm click band (`draw_click_band`), then the outline on top.

        Both carry the tags ``("region", tag)``, so `_on_canvas_region_click`
        selects the frame from anywhere in the band; a selected frame is
        orange and drawn thicker. ``dash`` marks a draft.
        """
        shown = "#d17a00" if selected else color
        tags = ("region", tag)
        draw_click_band(self._reading_canvas, coords, color=shown, tags=tags, x_factor=self._x_factor, y_factor=self._y_factor)
        extra = {"dash": dash} if dash else {}
        self._reading_canvas.create_rectangle(*coords, outline=shown, width=3 if selected else 2, tags=tags, **extra)

    def _on_canvas_region_click(self, event: object) -> None:
        """Click on a drawn region or draft: select it in the list (grey Superseiten-Bereiche in Schritt 2 are not clickable)."""
        current = self._reading_canvas.find_withtag("current")
        if not current:
            return
        tags = self._reading_canvas.gettags(current[0])
        region_tag = next(
            (tag for tag in tags if tag.startswith("region:") or tag.startswith("draft:")),
            None,
        )
        if region_tag is None:
            return
        region_id = region_tag.split(":", 1)[1]
        self._select_region_by_id(region_id)

    def _on_canvas_press(self, event: object) -> None:
        if not self._reading_active and not self._extra_mode_active:
            return
        x = float(self._reading_canvas.canvasx(event.x))
        y = float(self._reading_canvas.canvasy(event.y))
        self._drag_start = (x, y)
        if self._drag_rect_id is not None:
            self._reading_canvas.delete(self._drag_rect_id)
        self._drag_rect_id = self._reading_canvas.create_rectangle(
            x,
            y,
            x,
            y,
            outline="#1f6feb",
            width=2,
        )

    def _on_canvas_drag(self, event: object) -> None:
        if self._drag_start is None or self._drag_rect_id is None:
            return
        x0, y0 = self._drag_start
        x1 = float(self._reading_canvas.canvasx(event.x))
        y1 = float(self._reading_canvas.canvasy(event.y))
        self._reading_canvas.coords(self._drag_rect_id, x0, y0, x1, y1)

    def _on_canvas_drag_cancel(self, _reason) -> None:
        """Drag aborted (window lost focus): drop the rubber band without creating a region."""
        if self._drag_rect_id is not None:
            self._reading_canvas.delete(self._drag_rect_id)
            self._drag_rect_id = None
        self._drag_start = None

    def _on_canvas_release(self, event: object) -> None:
        """Finish a canvas drag: commit a pending redraw, or create a new draft region.

        After creating a new draft (both steps), focus moves straight
        into the Aufgaben/Punkte editor (`_focus_reading_task_input`) so the
        drawn region's tasks/points can be typed without an extra click.
        """
        if (not self._reading_active and not self._extra_mode_active) or self._drag_start is None:
            return
        if self._drag_rect_id is None:
            self._drag_start = None
            return

        x0, y0 = self._drag_start
        x1 = float(self._reading_canvas.canvasx(event.x))
        y1 = float(self._reading_canvas.canvasy(event.y))
        if abs(x1 - x0) < 5 or abs(y1 - y0) < 5:
            self._reading_canvas.delete(self._drag_rect_id)
            self._drag_rect_id = None
            self._drag_start = None
            return

        context = self._current_canvas_context()
        if context is None:
            self._reading_canvas.delete(self._drag_rect_id)
            self._drag_rect_id = None
            self._drag_start = None
            return
        student, page_number = context

        box = (
            min(x0, x1) * self._x_factor,
            min(y0, y1) * self._y_factor,
            max(x0, x1) * self._x_factor,
            max(y0, y1) * self._y_factor,
        )

        if self._try_apply_pending_redraw(student_pdf=student.pdf_filename, page_number=page_number, box=box):
            self._reading_canvas.delete(self._drag_rect_id)
            self._drag_rect_id = None
            self._drag_start = None
            return

        draft_id = f"draft-{uuid4().hex[:10]}"
        draft_student_pdf = student.pdf_filename if self._extra_mode_active else ""
        draft = DraftRegion(
            draft_id=draft_id,
            student_pdf=draft_student_pdf,
            page_number=page_number,
            box=box,
            area_codes=[self._next_area_label()],
        )
        self._draft_regions[draft_id] = draft

        self._selected_region_id = draft_id
        self._selected_region_kind = "draft"
        self._active_region_var.set("Draft")
        self._show_task_specs_in_editor([])  # the new draft starts empty, the previous one keeps its text
        self._refresh_region_editor()
        self._select_region_by_id(draft_id)

        self._reading_canvas.delete(self._drag_rect_id)
        self._drag_rect_id = None
        self._drag_start = None
        if self._extra_mode_active:
            self._status_var.set("Einzelseiten-Bereich markiert. Aufgaben eintippen oder anhaken – Enter oder „Speichern“ übernimmt.")
        else:
            self._status_var.set("Bereich markiert. Aufgaben eintragen - wird beim Verlassen des Feldes gespeichert.")
        self._focus_reading_task_input()

    def _on_canvas_mousewheel(self, event):
        """Mouse wheel over the reading canvas: scroll, Shift sideways (`handle_canvas_wheel`; no zoom, so Strg+Rad also scrolls)."""
        if not self._reading_active and not self._extra_mode_active:
            return None
        return handle_canvas_wheel(self._reading_canvas, event)
