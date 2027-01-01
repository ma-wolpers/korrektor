from __future__ import annotations

from korrektor.adapters.gui.main_window_region_specs import frame_caption
from korrektor.adapters.gui.page_origin_label import ORIGIN_TAG, draw_origin_label
from korrektor.adapters.gui.page_origin_texts import with_sign
from korrektor.adapters.gui.region_click_band import draw_click_band
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_origin import new_places

from bw_gui.contracts.pointer import DRAG_RESUME_MS
from bw_gui.runtime import bind_drag, bind_wheel, ui, widgets
from bw_gui.runtime.idle_render import IdleRenderScheduler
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
            resume_within=DRAG_RESUME_MS,
        )
        self._reading_zoom_renders = IdleRenderScheduler(self._reading_canvas)
        bind_wheel(self._reading_canvas, self._on_canvas_mousewheel)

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
        visible where they lie. On a page that came with a Nachscan every frame has the
        dot behind its name (`with_sign`). (The name field lives in the naming window.)
        """
        self._reading_canvas.delete("region")
        self._reading_canvas.delete("superseite")
        self._reading_canvas.delete(ORIGIN_TAG)
        context = self._current_canvas_context()
        if context is None or self._canvas_image_id is None:
            return
        student, page_number = context
        step2, new = self._extra_mode_active, self._reading_page_is_new(student, page_number)
        for region in self._current_exam.regions:
            if region.page_number != page_number:
                continue
            if region.student_pdf and (not step2 or region.student_pdf != student.pdf_filename):
                continue
            coords = self._box_to_canvas((region.box.x0, region.box.y0, region.box.x1, region.box.y1))
            if step2 and not region.student_pdf:
                self._reading_canvas.create_rectangle(*coords, outline="#9ca3af", dash=(3, 3), width=2, tags=("superseite",))
                caption = frame_caption(region.assigned_area_codes, self._region_caption(region))
                self._draw_caption(coords, with_sign(f"{caption} (Superseite)".lstrip(), new), color="#6b7280", tags=("superseite",))
                continue
            is_selected = self._selected_region_kind == "region" and region.region_id == self._selected_region_id
            self._draw_selectable_frame(coords, color="#0b8f59", selected=is_selected, tag=f"region:{region.region_id}")
            caption = frame_caption(region.assigned_area_codes, self._region_caption(region))
            self._draw_caption(coords, with_sign(caption, new), color="#0b6b43", tags=("region", f"region:{region.region_id}"))

        for draft in self._draft_regions.values():
            if draft.page_number != page_number or draft.student_pdf != (student.pdf_filename if step2 else ""):
                continue
            is_selected = self._selected_region_kind == "draft" and draft.draft_id == self._selected_region_id
            coords, tag = self._box_to_canvas(draft.box), f"draft:{draft.draft_id}"
            self._draw_selectable_frame(coords, color="#1f6feb", selected=is_selected, tag=tag, dash=(4, 2))
            self._draw_caption(coords, with_sign(frame_caption(draft.area_codes, self._draft_caption(draft)), new), color="#1f4fa3", tags=("region", tag))
        self._draw_reading_origin(student, page_number)
        self._keep_move_after_redraw()

    def _reading_page_is_new(self, student: StudentExam, page_number: int) -> bool:
        """Whether the shown page came with a Nachscan; never in the Superseite, which shows everybody's page."""
        return not self._shows_reading_superpage() and page_number in new_places(self._current_exam, student)

    def _shows_reading_superpage(self) -> bool:
        """True if Schritt 1 shows all Abgaben on top of each other."""
        return not self._extra_mode_active and bool(self._superpage_var.get())

    def _draw_reading_origin(self, student: StudentExam, page_number: int) -> None:
        """Label "● neu"/"alt" in the upper left corner of the page, only for a person who got new pages."""
        if not self._shows_reading_superpage() and new_places(self._current_exam, student):
            draw_origin_label(self._reading_canvas, 6, 6, new=self._reading_page_is_new(student, page_number))

    def _draw_caption(self, coords, text: str, *, color: str, tags: tuple[str, ...]) -> None:
        """Name and tasks of a frame (`frame_caption`) in its upper right corner, where little is written.

        Every frame carries its caption, in Schritt 1 and 2, alone and in the
        Schulpilot; only a frame with neither name nor tasks has none.

        ``tags`` are those of the frame, so the caption is clicked and moved
        with it (or not selectable, like the grey Superseiten frames).
        """
        if not text:
            return
        label = self._reading_canvas.create_text(coords[2] - 8, coords[1] + 6, anchor=ui.NE, text=text, fill=color, tags=tags)
        x0, y0, x1, y1 = self._reading_canvas.bbox(label)
        self._reading_canvas.create_rectangle(x0 - 4, y0 - 2, x1 + 4, y1 + 2, fill="#ffffff", outline="", tags=tags)
        self._reading_canvas.tag_raise(label)

    def _box_to_canvas(self, box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        """A box in PDF points as canvas pixels of the shown page."""
        x0, y0, x1, y1 = box
        return x0 / self._x_factor, y0 / self._y_factor, x1 / self._x_factor, y1 / self._y_factor

    def _draw_selectable_frame(self, coords, *, color: str, selected: bool, tag: str, dash: tuple[int, int] | None = None) -> None:
        """One clickable frame (region or draft): the 1 cm click band (`draw_click_band`), then the outline on top.

        Both carry the tags ``("region", tag)``, so `_frame_at` finds the
        frame from anywhere in the band and a move shifts all its items; a
        selected frame is orange and drawn thicker. ``dash`` marks a draft.
        """
        shown = "#d17a00" if selected else color
        tags = ("region", tag)
        draw_click_band(self._reading_canvas, coords, color=shown, tags=tags, x_factor=self._x_factor, y_factor=self._y_factor)
        extra = {"dash": dash} if dash else {}
        self._reading_canvas.create_rectangle(*coords, outline=shown, width=3 if selected else 2, tags=tags, **extra)
