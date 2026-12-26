"""The window: open PDFs, click the cut, turn pages, leave pages out, export."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from bw_gui.contracts.events import EventResult
from bw_gui.contracts.key_spec import KeySpec
from bw_gui.contracts.pointer import Button, ClickEvent
from bw_gui.contracts.widget_events import HoverEvent
from bw_gui.dialogs.export_feedback import export_error_text
from bw_gui.files import FileServiceError
from bw_gui.runtime import ApplicationShortcutBinder, BwBaseWindow, bind_click, bind_hover, on_resize, ui, widgets
from bw_gui.runtime.idle_render import IdleRenderScheduler
from bw_gui.theming import canvas_fill, canvas_text_fill, theme_canvas

from korrektor.adapters.gui.dialog_services import filedialog, messagebox
from korrektor.adapters.gui.import_split_ordering import natural_sort_paths
from korrektor.adapters.gui.import_split_texts import source_problems_text
from korrektor.adapters.gui.local_keys import DELETE, PAGE_NEXT_KEY, PAGE_PREV_KEY
from korrektor.infrastructure.pdf.pdf_merger import PdfImportError, open_merged_pdf
from korrektor.infrastructure.pdf.pdf_sources import inspect_pdf_sources
from tools.uebungsseiten.export import RENDER_ERRORS, default_folder_name, export_pages, page_size, render_page
from tools.uebungsseiten.session import PracticeSession

TITLE = "Übungsseiten"
HELP_TEXT = "Klick: hier abschneiden  ·  Rechtsklick: Schnitt entfernen  ·  Pfeiltasten: blättern  ·  Entf: Seite weglassen / zurückholen"
START_TEXT = "PDFs öffnen, dann auf jeder Seite unter den Namen klicken."
_MARGIN = 8


class PracticePagesWindow(BwBaseWindow):
    """One page at a time, fitted into the window; everything above the cut is greyed out."""

    def __init__(self, *, start_maximized: bool = True) -> None:
        """Build the window with an empty session.

        Args:
            start_maximized: ``False`` for tests.
        """
        self.session = PracticeSession()
        self._photo: ui.PhotoImage | None = None
        self._image_box = (0, 0, 0, 0)  # left, top, width, height of the page on the canvas
        self._canvas: ui.Canvas | None = None
        super().__init__(title=TITLE, geometry="1000x900", on_close=self._confirm_close, start_maximized=start_maximized)
        self._bind_input()

    def build_content(self, frame) -> None:
        """Toolbar on top, key help at the bottom, the page canvas in between."""
        toolbar = widgets.Frame(frame, padding=(8, 6))
        toolbar.pack(side=ui.TOP, fill=ui.X)
        widgets.Button(toolbar, text="PDFs öffnen…", command=self.open_pdfs, takefocus=False).pack(side=ui.LEFT)
        widgets.Button(
            toolbar, text="Exportieren…", style="Action.Primary.TButton", command=self.export, takefocus=False
        ).pack(side=ui.LEFT, padx=(8, 0))
        self._status = ui.StringVar(master=self.tk_root, value="")
        widgets.Label(toolbar, textvariable=self._status, anchor=ui.W).pack(side=ui.LEFT, fill=ui.X, expand=True, padx=(16, 0))
        widgets.Label(frame, text=HELP_TEXT, style="Muted.TLabel", anchor=ui.CENTER, padding=(8, 4)).pack(side=ui.BOTTOM, fill=ui.X)
        self._canvas = ui.Canvas(frame, cursor="crosshair")
        self._canvas.pack(side=ui.TOP, fill=ui.BOTH, expand=True)
        theme_canvas(self._canvas)
        self._renders = IdleRenderScheduler(self._canvas)

    def apply_theme(self, theme_key: str) -> None:
        """Re-theme the canvas and its drawn items together with the window."""
        super().apply_theme(theme_key)
        if self._canvas is not None:
            theme_canvas(self._canvas)
            self.refresh()

    def _bind_input(self) -> None:
        """Connect keys and mouse with the session."""
        self._shortcuts = ApplicationShortcutBinder(self.tk_root)
        rows = (
            ((PAGE_PREV_KEY, KeySpec.parse("Up")), "page.previous", lambda: self._change(lambda: self.session.step(-1))),
            ((PAGE_NEXT_KEY, KeySpec.parse("Down")), "page.next", lambda: self._change(lambda: self.session.step(1))),
            ((DELETE,), "page.drop", lambda: self._change(self.session.toggle_dropped)),
        )
        for keys, name, action in rows:
            self._shortcuts.bind(keys, lambda _event, run=action: self._run_key(run), binding_id=name, intent=name)
        bind_click(self._canvas, self._on_click)
        bind_click(self._canvas, lambda _event: self._change(lambda: self.session.set_cut(None)), button=Button.SECONDARY)
        bind_hover(self._canvas, on_motion=self._on_hover, on_leave=lambda _event: self._canvas.delete("hover"))
        on_resize(self._canvas, lambda _event: self.refresh())

    def _run_key(self, action) -> EventResult:
        """Run a key's action and consume the key."""
        action()
        return EventResult.HANDLED

    def _change(self, action) -> None:
        """Change the session and show the result."""
        action()
        self.refresh()

    # -- mouse ------------------------------------------------------------------

    def _fraction_at(self, x: int, y: int) -> float | None:
        """Height on the page (0 = top, 1 = bottom) at canvas pixel ``(x, y)``, ``None`` beside the page."""
        left, top, width, height = self._image_box
        if not width or not (left <= x <= left + width and top <= y <= top + height):
            return None
        return (y - top) / height

    def _on_click(self, event: ClickEvent) -> None:
        """Cut the page at the clicked height; clicks beside the page do nothing."""
        fraction = self._fraction_at(event.x, event.y)
        if fraction is not None:
            self._change(lambda: self.session.set_cut(fraction))

    def _on_hover(self, event: HoverEvent) -> None:
        """Show where a click would cut."""
        self._canvas.delete("hover")
        if self._fraction_at(event.x, event.y) is not None:
            left, _top, width, _height = self._image_box
            line = self._canvas.create_line(left, event.y, left + width, event.y, dash=(6, 4), tags="hover")
            canvas_fill(self._canvas, line, token="accent")

    # -- drawing ----------------------------------------------------------------

    def refresh(self) -> None:
        """Redraw page and status once Tk is idle (holding an arrow key costs one rendering, not many)."""
        self._renders.mark("page", self._draw)

    def _draw(self) -> None:
        """Draw the current page fitted into the canvas, the removed part greyed out, and the status line."""
        canvas, page = self._canvas, self.session.current
        canvas.delete("all")
        self._photo, self._image_box = None, (0, 0, 0, 0)
        canvas_width, canvas_height = canvas.winfo_width(), canvas.winfo_height()
        if page is None:
            self._status.set("")
            self._draw_text(canvas_width // 2, canvas_height // 2, START_TEXT, token="fg_muted")
            return
        self._status.set(self._status_text())
        try:
            width, height = page_size(page)
            scale = max(0.05, min((canvas_width - 2 * _MARGIN) / width, (canvas_height - 2 * _MARGIN) / height))
            pixmap = render_page(page, scale)
        except RENDER_ERRORS as exc:
            self._draw_text(canvas_width // 2, canvas_height // 2, f"Seite nicht darstellbar ({exc})", token="danger")
            return
        self._photo = ui.PhotoImage(master=self.tk_root, data=pixmap.tobytes("ppm"), format="ppm")
        left, top = max(_MARGIN, (canvas_width - pixmap.width) // 2), _MARGIN
        self._image_box = (left, top, pixmap.width, pixmap.height)
        canvas.create_image(left, top, anchor=ui.NW, image=self._photo)
        if page.dropped:
            self._shade(pixmap.height)
            self._draw_text(left + pixmap.width // 2, top + pixmap.height // 2, "wird weggelassen", token="danger")
        elif page.cut is not None:
            cut = round(page.cut * pixmap.height)
            self._shade(cut)
            line = canvas.create_line(left, top + cut, left + pixmap.width, top + cut, width=2)
            canvas_fill(canvas, line, token="danger")

    def _shade(self, height: int) -> None:
        """Grey out the uppermost ``height`` pixels of the shown page."""
        left, top, width, _height = self._image_box
        shade = self._canvas.create_rectangle(left, top, left + width, top + height, stipple="gray75", outline="")
        canvas_fill(self._canvas, shade, token="fg_muted")

    def _draw_text(self, x: int, y: int, text: str, *, token: str) -> None:
        """Write a centred message on the canvas in a theme colour."""
        item = self._canvas.create_text(x, y, text=text, font=("TkDefaultFont", 18, "bold"))
        canvas_text_fill(self._canvas, item, token=token)

    def _status_text(self) -> str:
        """Position, source and how many pages have no cut yet."""
        session, page = self.session, self.session.current
        text = f"Seite {session.index + 1} von {len(session.pages)}  ·  {page.source_name}, S. {page.document_page}"
        uncut = len(session.uncut_indices())
        return f"{text}  ·  noch ohne Schnitt: {uncut}" if uncut else f"{text}  ·  alle Seiten bearbeitet"

    # -- files ------------------------------------------------------------------

    def open_pdfs(self) -> None:
        """Ask for one or more PDFs and append their pages; the files are only read."""
        selected = filedialog.askopenfilenames(
            parent=self.tk_root, title="PDFs mit Schülerlösungen wählen", filetypes=[("PDF-Dateien", "*.pdf")]
        )
        if not selected:
            return
        infos, problems = inspect_pdf_sources(natural_sort_paths(Path(raw) for raw in selected))
        if problems:
            messagebox.showerror("PDFs nicht geöffnet", source_problems_text(problems), parent=self.tk_root)
            return
        try:
            merged, spans = open_merged_pdf([info.path for info in infos])
        except PdfImportError as exc:
            messagebox.showerror("PDFs nicht geöffnet", str(exc), parent=self.tk_root)
            return
        self.session.add(merged, [(span.path.name, span.page_count) for span in spans])
        self._canvas.focus_set()
        self.refresh()

    def export(self) -> None:
        """Ask for the place and write the remaining pages into a new folder there."""
        pages = self.session.exported_pages()
        if not pages:
            messagebox.showinfo(TITLE, "Es gibt keine Seiten zum Exportieren.", parent=self.tk_root)
            return
        if not self._confirm_uncut_pages():
            return
        chosen = filedialog.askdirectory(parent=self.tk_root, title="Wo soll der neue Ordner mit den Übungsseiten entstehen?")
        if not chosen:
            return
        folder = Path(chosen) / default_folder_name(datetime.now())
        try:
            result = export_pages(pages, folder, lambda number: self._show_progress(number, len(pages)))
        except FileServiceError as exc:
            messagebox.showerror("Export unvollständig", export_error_text(exc), parent=self.tk_root)
            return
        finally:
            self.refresh()
        written = len(result.artifacts)
        if written < len(pages):
            reason = export_error_text(result.failures[0].error) if result.failures else "Die Dateien gibt es dort schon."
            messagebox.showerror("Export unvollständig", f"{written} von {len(pages)} Seiten geschrieben.\n\n{reason}", parent=self.tk_root)
            return
        self.session.unsaved = False
        messagebox.showinfo("Export fertig", f"{written} Seiten ohne Namensbereich in:\n{folder}", parent=self.tk_root)

    def _confirm_uncut_pages(self) -> bool:
        """Ask before whole pages are exported; "Nein" shows the first one."""
        uncut = self.session.uncut_indices()
        if not uncut or messagebox.askyesno(
            "Seiten ohne Schnitt",
            f"{len(uncut)} Seite(n) haben keinen Schnitt und werden ganz exportiert. Steht dort wirklich kein Name?\n\n"
            "Ja: exportieren. Nein: erste dieser Seiten zeigen.",
            parent=self.tk_root,
        ):
            return True
        self.session.index = uncut[0]
        self.refresh()
        return False

    def _show_progress(self, number: int, total: int) -> None:
        """Status line during the export (it blocks the window)."""
        self._status.set(f"Exportiere Seite {number} von {total} …")
        self.tk_root.update_idletasks()

    def _confirm_close(self) -> bool:
        """Ask before cuts that were never exported are lost."""
        return not self.session.unsaved or messagebox.askyesno(
            "Übungsseiten schließen", "Die Schnitte sind noch nicht exportiert und gehen verloren. Trotzdem schließen?", parent=self.tk_root
        )
